package top.qiuli55.flux.mobile.notify

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.MainActivity
import top.qiuli55.flux.mobile.R
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.NotificationPrefs
import top.qiuli55.flux.mobile.data.SettingsStore
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.ui.v2.V2TaskStatus
import top.qiuli55.flux.mobile.ui.v2.isFinished
import top.qiuli55.flux.mobile.ui.v2.toV2TaskStatus

/**
 * 应用级任务提醒服务。
 *
 * 工程没有 FCM / 云推送，所以这里用前台服务 + 轮询 `GET /tasks?unfinished=true` 的方式，
 * 在用户离开聊天回到桌面后仍能发现「等待决策」和「任务结束」。只拉未结束任务
 * （FluxApi.listUnfinishedTasks，按 offset 分页取全），进行中的旧任务不会被
 * 大量已完成历史挤到 limit 之外；不为每个对话各开一条 SSE，连接与耗电都可控。
 *
 * 限制写清楚：应用被系统彻底划掉后，前台服务也会停；需要重新打开 Flux 才会继续提醒。
 */
class TaskAlertService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var pollJob: Job? = null
    private var foregroundStarted = false
    private val lastStatuses = mutableMapOf<String, V2TaskStatus>()
    private lateinit var dedupe: AlertDeduplicator
    private val settings by lazy { SettingsStore(applicationContext) }

    override fun onCreate() {
        super.onCreate()
        NotificationChannels.ensure(this)
        dedupe = AlertDeduplicator(initial = loadDedupe())
        foregroundStarted = startAsForeground()
        if (!foregroundStarted) {
            // 无法进入前台就不要继续跑：否则 startForegroundService 的超时机制会杀掉进程。
            stopSelf()
            return
        }
        pollJob = scope.launch { pollLoop() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (!foregroundStarted) return START_NOT_STICKY
        // 已在 onCreate 里进入前台；后续 start 只需保证轮询在跑。
        if (pollJob?.isActive != true) pollJob = scope.launch { pollLoop() }
        return START_NOT_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        pollJob?.cancel()
        scope.cancel()
        stopForegroundCompat()
        super.onDestroy()
    }

    // ------------------------------------------------------------ 前台服务

    private fun startAsForeground(): Boolean {
        val notification = ongoingNotification(0)
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                ServiceCompat.startForeground(
                    this,
                    ONGOING_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
                )
            } else {
                startForeground(ONGOING_ID, notification)
            }
            true
        } catch (e: Exception) {
            // Android 12+ 在后台不允许启动前台服务；只影响后台提醒，不打断主流程。
            Log.w(TAG, "startForeground failed: ${e.message}")
            false
        }
    }

    private fun updateOngoing(watchCount: Int) {
        runCatching {
            NotificationManagerCompat.from(this).notify(ONGOING_ID, ongoingNotification(watchCount))
        }.onFailure { Log.w(TAG, "update ongoing notification failed: ${it.message}") }
    }

    private fun ongoingNotification(watchCount: Int): Notification {
        val text = if (watchCount > 0) {
            "正在关注 $watchCount 个进行中的任务；完成或需要决策时会提醒你。"
        } else {
            "正在关注任务状态；有进展时会提醒你。"
        }
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, NotificationChannels.WATCH)
            .setSmallIcon(R.drawable.ic_flux_monochrome)
            .setContentTitle("Flux 正在关注任务")
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setOngoing(true)
            .setSilent(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setContentIntent(open)
            .build()
    }

    private fun stopForegroundCompat() {
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
    }

    // ------------------------------------------------------------ 轮询

    private suspend fun pollLoop() {
        while (scope.isActive) {
            val prefs = runCatching { settings.notificationPrefs.first() }
                .getOrElse { NotificationPrefs() }
            if (!prefs.anyAlertEnabled) break

            val config = runCatching { FluxEnv.configWithFreshToken() }.getOrNull()
            if (config != null && config.isComplete) {
                val api = FluxEnv.api(config)
                val tasks = runCatching { api.listUnfinishedTasks() }.getOrNull()
                if (tasks != null && evaluate(tasks, prefs, api)) break
            }
            delay(POLL_INTERVAL_MS)
        }
        stopSelf()
    }

    /**
     * 对比上一轮状态，发出需要发的提醒。
     *
     * - 决策：`pending_decision` 或 `waiting_for_user_decision`，同一决策只发一次；
     * - 完成：任务从「未结束」列表消失后回查详情，确认终态才发；避免服务启动时
     *   把历史已完成任务全部补弹一遍，同一轮 run 只发一次。
     *
     * @return true 表示没有需要继续关注的任务，服务可以退出。
     */
    private suspend fun evaluate(
        tasks: List<Task>,
        prefs: NotificationPrefs,
        api: FluxApi,
    ): Boolean {
        // 只以未结束任务为准：旧后端会忽略 unfinished 参数、把已结束任务一起返回，
        // 若照单记录就会覆盖掉上一轮的运行态、又留在 activeIds 里，导致
        // goneWatchedTaskIds 永远为空、永远不回查发完成通知（见 unfinishedTaskStatuses）。
        val unfinished = unfinishedTaskStatuses(tasks)
        val watchCount = unfinished.size
        updateOngoing(watchCount)

        val foreground = AppVisibility.foreground
        val viewedTaskId = AppVisibility.viewedTaskId
        var changed = false

        // 决策提醒只对未结束任务评估：已结束任务不再需要决策，也不该被弹。
        tasks.filter { it.id in unfinished }.forEach { task ->
            if (prefs.decisionAlerts) {
                val key = decisionKey(task)
                if (key != null &&
                    shouldSendAlert(AlertKind.DECISION, prefs, task.id, foreground, viewedTaskId) &&
                    dedupe.firstTime(key)
                ) {
                    changed = true
                    if (!FluxNotificationCenter.notifyDecision(this, task, key)) {
                        // 权限 / 渠道问题：撤销去重，等用户打开后下一轮还能再试。
                        dedupe.forget(key)
                    }
                }
            }
        }
        // 用同一份未结束状态更新 lastStatuses：已结束任务不写 / 不覆盖，
        // 保留上一轮的运行态，本轮差集里才能被 goneWatchedTaskIds 认成「消失」。
        lastStatuses.putAll(unfinished)

        // 只轮询未结束任务后，结束的任务会直接从列表消失。对「上一轮还在关注、
        // 这一轮不见了」的任务回查一次详情，确认终态才能发出完成 / 失败 / 取消提醒。
        // 旧后端忽略 unfinished / offset 时，也只能靠这份已跟踪任务的差集回查恢复
        // 列表外提醒。从未被跟踪、一开始就在前 200 条之外的更早任务无法被发现，
        // 这是旧后端下的产品限制，不能用别的接口绕过。
        val activeIds = unfinished.keys
        var unresolved = false
        goneWatchedTaskIds(activeIds, lastStatuses).forEach { taskId ->
            when (val found = lookupTask(api, taskId)) {
                Lookup.Unresolved -> unresolved = true
                Lookup.Deleted -> lastStatuses.remove(taskId)
                is Lookup.Found -> {
                    val task = found.task
                    // 旧后端分页可能把仍运行的任务挤出前 200 条；回查未结束时保留跟踪，
                    // 下一轮继续靠差集回查，只有终态才移除并进入现有完成提醒路径。
                    applyLookedUpTaskStatus(lastStatuses, task)
                    // 被挤出的任务每轮都靠详情回查，决策提醒也必须在这里评估；
                    // 未结束条件挡住终态残留的 pending_decision，去重避免每轮重弹。
                    if (prefs.decisionAlerts && !task.status.toV2TaskStatus().isFinished) {
                        val key = decisionKey(task)
                        if (key != null &&
                            shouldSendAlert(
                                AlertKind.DECISION,
                                prefs,
                                task.id,
                                foreground,
                                viewedTaskId,
                            ) &&
                            dedupe.firstTime(key)
                        ) {
                            changed = true
                            if (!FluxNotificationCenter.notifyDecision(this, task, key)) {
                                dedupe.forget(key)
                            }
                        }
                    }
                    if (prefs.taskAlerts && task.status.toV2TaskStatus().isFinished) {
                        val key = finishedKey(task)
                        if (key != null &&
                            shouldSendAlert(
                                AlertKind.FINISHED,
                                prefs,
                                task.id,
                                foreground,
                                viewedTaskId,
                            ) &&
                            dedupe.firstTime(key)
                        ) {
                            changed = true
                            if (!FluxNotificationCenter.notifyFinished(this, task, key)) {
                                dedupe.forget(key)
                            }
                        }
                    }
                }
            }
        }

        if (changed) saveDedupe()
        // 回查失败或仍运行的任务被挤出列表时都先别退出：下一轮继续回查直到终态。
        return watchCount == 0 && lastStatuses.isEmpty() && !unresolved
    }

    /** 回查已从「未结束」列表消失的任务；404 视为已删除，其它失败留待下一轮重试。 */
    private suspend fun lookupTask(api: FluxApi, taskId: String): Lookup =
        try {
            Lookup.Found(api.getTask(taskId))
        } catch (e: FluxApiException) {
            if (e.code == "not_found") Lookup.Deleted else Lookup.Unresolved
        } catch (e: Exception) {
            Log.w(TAG, "lookup task $taskId failed: ${e.message}")
            Lookup.Unresolved
        }

    private sealed interface Lookup {
        data class Found(val task: Task) : Lookup
        object Deleted : Lookup
        object Unresolved : Lookup
    }

    // ------------------------------------------------------------ 去重持久化

    private fun loadDedupe(): List<String> =
        getSharedPreferences(DEDUPE_PREFS, MODE_PRIVATE)
            .getStringSet(DEDUPE_KEY, emptySet())
            .orEmpty()
            .toList()

    private fun saveDedupe() {
        getSharedPreferences(DEDUPE_PREFS, MODE_PRIVATE)
            .edit()
            .putStringSet(DEDUPE_KEY, dedupe.snapshot().toSet())
            .apply()
    }

    companion object {
        private const val TAG = "FluxTaskAlert"
        private const val ONGOING_ID = 0x464C5558 // "FLUX"
        private const val POLL_INTERVAL_MS = 5_000L
        private const val DEDUPE_PREFS = "flux_notification_dedupe"
        private const val DEDUPE_KEY = "keys"
        private const val ACTION_START = "top.qiuli55.flux.mobile.action.START_TASK_ALERTS"
        private const val ACTION_STOP = "top.qiuli55.flux.mobile.action.STOP_TASK_ALERTS"

        fun start(context: Context) {
            runCatching {
                ContextCompat.startForegroundService(
                    context,
                    Intent(context, TaskAlertService::class.java).setAction(ACTION_START),
                )
            }.onFailure { Log.w(TAG, "start alerts service failed: ${it.message}") }
        }

        fun stop(context: Context) {
            runCatching { context.stopService(Intent(context, TaskAlertService::class.java)) }
        }
    }
}
