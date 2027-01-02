package top.qiuli55.flux.buildlogic

import org.gradle.api.GradleException

/**
 * FE-20 / FE-00-c：release 签名门禁的纯函数部分。
 *
 * 约定见 docs/ENGINEERING.md 5.7：
 *   * release（以及任何要分发的变体）只用官方 keystore，路径默认
 *     `/home/box/.secrets/flux-dist/flux-a-release.jks`，可用 `FLUX_KEYSTORE_PATH` 覆盖；
 *   * 口令、别名只从环境变量或 gitignored 的 `signing.properties` 读取，**不打印**；
 *   * 请求 release 的 assemble / bundle / package / sign 类任务时，keystore 不存在或口令缺失
 *     必须让构建失败，不得回落 AGP 默认 debug 签名；
 *   * 只跑 debug / 测试时不触发门禁。
 *
 * 这里刻意不接触 AGP、不读 keystore 内容，输入全部显式传入，便于 JVM 单测。
 */
data class ReleaseSigningInputs(
    val keystorePath: String,
    val keystoreExists: Boolean,
    val storePassword: String?,
    val keyAlias: String?,
    val keyPassword: String?,
)

object ReleaseSigningGate {

    /** 构建机上的官方 keystore 默认路径（不读内容，只判断存在性）。 */
    const val DEFAULT_KEYSTORE_PATH = "/home/box/.secrets/flux-dist/flux-a-release.jks"

    /**
     * release 分发任务的判定前缀。必须是任务名的开头，避免把
     * `packageReleaseResources`（minifyReleaseWithR8 的依赖）、
     * `processReleaseManifestForPackage` 误判成签名任务。
     * `minifyReleaseWithR8`、`lintRelease`、`testReleaseUnitTest` 不触发门禁。
     */
    private val DISTRIBUTION_TASK_PREFIXES = listOf("assemble", "bundle", "package", "sign")

    /**
     * 解析签名输入。优先级：环境变量 > signing.properties > 默认路径 / 空口令。
     * 绝不提供 `android`、`androiddebugkey` 之类的历史 debug 默认值。
     */
    fun resolve(
        environment: Map<String, String>,
        signingProperties: Map<String, String>,
        keystoreExists: (String) -> Boolean,
    ): ReleaseSigningInputs {
        fun env(name: String): String? = environment[name]?.takeIf { it.isNotBlank() }
        fun prop(name: String): String? = signingProperties[name]?.takeIf { it.isNotBlank() }

        val path = env("FLUX_KEYSTORE_PATH")
            ?: prop("storeFile")
            ?: DEFAULT_KEYSTORE_PATH

        return ReleaseSigningInputs(
            keystorePath = path,
            keystoreExists = keystoreExists(path),
            storePassword = env("FLUX_KEYSTORE_PASSWORD") ?: prop("storePassword"),
            keyAlias = env("FLUX_KEY_ALIAS") ?: prop("keyAlias"),
            keyPassword = env("FLUX_KEY_PASSWORD") ?: prop("keyPassword"),
        )
    }

    /**
     * 任务路径是否属于“release 的 assemble / bundle / package / sign 类任务”。
     * 只看任务名，避免把 `:app:minifyReleaseWithR8`、`lintRelease`、`testReleaseUnitTest`
     * 也算进门禁（它们不签名，本地验证需要能单独跑）。
     */
    fun isReleaseDistributionTask(taskPath: String): Boolean {
        val taskName = taskPath.substringAfterLast(':').lowercase()
        if (!taskName.contains("release")) return false
        // 资源打包任务不是 APK 分发任务。
        if (taskName.contains("resources")) return false
        return DISTRIBUTION_TASK_PREFIXES.any { prefix -> taskName.startsWith(prefix) }
    }

    /** 返回所有阻断项；列表为空表示可以签名。错误信息只含变量名与路径，绝不含口令值。 */
    fun problems(inputs: ReleaseSigningInputs): List<String> = buildList {
        if (!inputs.keystoreExists) {
            add("官方 keystore 不存在：${inputs.keystorePath}")
        }
        if (inputs.storePassword.isNullOrBlank()) {
            add("缺少 FLUX_KEYSTORE_PASSWORD（或 signing.properties 的 storePassword）")
        }
        if (inputs.keyAlias.isNullOrBlank()) {
            add("缺少 FLUX_KEY_ALIAS（或 signing.properties 的 keyAlias）")
        }
        if (inputs.keyPassword.isNullOrBlank()) {
            add("缺少 FLUX_KEY_PASSWORD（或 signing.properties 的 keyPassword）")
        }
    }

    /** 门禁：不满足时抛 GradleException，让构建在任务执行前失败。 */
    fun requireReady(inputs: ReleaseSigningInputs) {
        val problems = problems(inputs)
        if (problems.isNotEmpty()) {
            throw GradleException(
                "FE-20 签名门禁：release 构建必须使用官方 keystore，且不得回落 debug 签名。" +
                    problems.joinToString("；") +
                    "。keystore 路径可用 FLUX_KEYSTORE_PATH 覆盖。"
            )
        }
    }
}
