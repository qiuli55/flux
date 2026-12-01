/**
 * 自动化（R6）：侧栏「资源与管理 → 自动化」。
 *
 * 与「创作」分开：这里管理定时 / 手动运行的独立任务；权限模式必须显式选择，
 * 每次运行都是新的独立会话，且不得超出已保存权限。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api, ApiError } from "../api/client";
import type {
  Automation,
  AutomationInput,
  AutomationRun,
  AutomationSchedule,
  PermissionMode,
} from "../api/types";
import { pathFor } from "../app/router";
import { toast } from "../app/toast";
import { PermissionModeSelect } from "../components/permission/PermissionModeSelect";
import { Modal } from "../shell/Overlay";
import {
  Badge,
  Button,
  Card,
  Empty,
  Input,
  PageHead,
  Segmented,
  Switch,
  Textarea,
} from "../shell/ui";

const AGENT_OPTIONS = [
  { value: "dsh", label: "内置 DSH" },
  { value: "codex", label: "Codex" },
  { value: "opencode", label: "OpenCode" },
  { value: "claude-code", label: "Claude Code" },
];

const AGENT_LABELS: Record<string, string> = Object.fromEntries(
  AGENT_OPTIONS.map((item) => [item.value, item.label]),
);

const RUN_LABELS: Record<string, string> = {
  running: "运行中",
  succeeded: "成功",
  failed: "失败",
  cancelled: "已取消",
  skipped: "跳过",
};

function errorText(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
}

function localTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN");
}

function scheduleText(item: Automation): string {
  if (item.trigger === "manual") return "仅手动";
  const schedule = item.schedule;
  if (!schedule) return "定时";
  const weekday =
    schedule.kind === "weekdays"
      ? "每个工作日"
      : schedule.kind === "weekly"
        ? `每周${["一", "二", "三", "四", "五", "六", "日"][
            Number(schedule.weekday) || 0
          ]}`
        : "每天";
  return `${weekday} ${schedule.time}（${item.timezone}）`;
}

interface FormState {
  name: string;
  agent: string;
  prompt: string;
  working_directory: string;
  trigger: "scheduled" | "manual";
  enabled: boolean;
  kind: "daily" | "weekdays" | "weekly";
  time: string;
  weekday: number;
  permission_mode: PermissionMode;
}

const EMPTY_FORM: FormState = {
  name: "",
  agent: "dsh",
  prompt: "",
  working_directory: "",
  trigger: "scheduled",
  enabled: true,
  kind: "daily",
  time: "09:00",
  weekday: 0,
  permission_mode: "normal",
};

function formFrom(item: Automation): FormState {
  return {
    name: item.name,
    agent: item.agent,
    prompt: item.prompt,
    working_directory: item.working_directory,
    trigger: item.trigger,
    enabled: item.enabled,
    kind: item.schedule?.kind ?? "daily",
    time: item.schedule?.time ?? "09:00",
    weekday: Number(item.schedule?.weekday ?? 0) || 0,
    permission_mode: item.permission_mode,
  };
}

function toPayload(form: FormState): AutomationInput {
  const schedule: AutomationSchedule | null =
    form.trigger === "scheduled"
      ? {
          kind: form.kind,
          time: form.time,
          ...(form.kind === "weekly" ? { weekday: form.weekday } : {}),
        }
      : null;
  return {
    name: form.name.trim(),
    agent: form.agent,
    prompt: form.prompt.trim(),
    working_directory: form.working_directory.trim(),
    trigger: form.trigger,
    enabled: form.enabled,
    schedule,
    timezone: localTimezone(),
    permission_mode: form.permission_mode,
  };
}

export function AutomationsPage() {
  const [items, setItems] = useState<Automation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Automation | "new" | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [busy, setBusy] = useState<string | null>(null);
  const [runsFor, setRunsFor] = useState<Automation | null>(null);
  const [runs, setRuns] = useState<AutomationRun[]>([]);
  const [confirmDelete, setConfirmDelete] = useState<Automation | null>(null);
  const location = useLocation();
  const navigate = useNavigate();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setItems(await api.listAutomations());
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openNew = () => {
    setForm({ ...EMPTY_FORM });
    setEditing("new");
  };

  const openEdit = (item: Automation) => {
    setForm(formFrom(item));
    setEditing(item);
  };

  const save = async () => {
    if (!form.name.trim() || !form.prompt.trim()) {
      toast("名称与提示词都不能为空", "error");
      return;
    }
    setBusy("save");
    try {
      const payload = toPayload(form);
      if (editing && editing !== "new") {
        await api.updateAutomation(editing.id, payload);
        toast("自动化已更新");
      } else {
        await api.createAutomation(payload);
        toast("自动化已创建");
      }
      setEditing(null);
      await load();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(null);
    }
  };

  const toggle = async (item: Automation) => {
    setBusy(item.id);
    try {
      await api.updateAutomation(item.id, { enabled: !item.enabled });
      await load();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(null);
    }
  };

  const run = async (item: Automation) => {
    setBusy(item.id);
    try {
      const record = await api.runAutomation(item.id);
      toast(
        record.status === "skipped"
          ? record.reason || "上一轮仍在运行，本轮跳过"
          : "已创建新的独立会话",
      );
      await load();
      if (record.task_id) {
        navigate(`${pathFor("solo", location.pathname)}?task=${record.task_id}`);
      }
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(null);
    }
  };

  const remove = async (item: Automation) => {
    setBusy(item.id);
    try {
      await api.deleteAutomation(item.id);
      setConfirmDelete(null);
      toast("已删除并停止调度；运行历史仍保留");
      await load();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(null);
    }
  };

  const openRuns = async (item: Automation) => {
    setBusy(item.id);
    try {
      setRuns(await api.listAutomationRuns(item.id));
      setRunsFor(item);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(null);
    }
  };

  const riskNote = useMemo(() => {
    if (form.permission_mode === "unattended") {
      return "免审核是无人值守：运行中不会再弹出任何确认，风险由你承担。";
    }
    if (form.permission_mode === "full") {
      return "完全访问权限更高：自动化运行中不会等待确认，受保护操作将失败并给出中文说明。";
    }
    return "";
  }, [form.permission_mode]);

  return (
    <>
      <PageHead
        title="自动化"
        desc="让任务定时或手动独立运行；每次运行都是新的会话，不复用上一次上下文。"
      >
        <Button variant="primary" onClick={openNew}>
          新建自动化
        </Button>
      </PageHead>

      {loading ? <Card pad>正在加载自动化…</Card> : null}
      {error ? (
        <Card pad>
          <div role="alert">加载失败：{error}</div>
          <Button onClick={() => void load()}>重试</Button>
        </Card>
      ) : null}

      {!loading && !error && items.length === 0 ? (
        <Empty
          icon="clock"
          title="还没有自动化"
          desc="新建一条定时或手动自动化，让工作按计划独立运行。"
        />
      ) : null}

      <div className="fx-col fx-gap-3">
        {items.map((item) => (
          <Card key={item.id} pad>
            <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
              <div style={{ flex: 1 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <b>{item.name}</b>
                  <Badge tone={item.enabled ? "green" : "default"}>
                    {item.enabled ? "已启用" : "已停用"}
                  </Badge>
                  <Badge>{AGENT_LABELS[item.agent] ?? item.agent}</Badge>
                  <Badge tone={item.permission_mode === "unattended" ? "orange" : "default"}>
                    {item.permission_mode === "unattended"
                      ? "免审核"
                      : item.permission_mode === "full"
                        ? "完全访问"
                        : item.permission_mode === "plan"
                          ? "Plan · 只读"
                          : "正常"}
                  </Badge>
                </div>
                <div className="fx-d" style={{ marginTop: 6 }}>
                  {scheduleText(item)} · 下次运行：{formatTime(item.next_run_at)}
                </div>
                <div className="fx-d">工作目录：{item.working_directory || "使用默认工作区"}</div>
                {item.latest_run ? (
                  <div className="fx-d" role="note">
                    最近一次：{RUN_LABELS[item.latest_run.status] ?? item.latest_run.status}
                    {item.latest_run.reason ? ` · ${item.latest_run.reason}` : ""}
                  </div>
                ) : null}
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                <Button variant="ghost" busy={busy === item.id} onClick={() => void run(item)}>
                  立即运行
                </Button>
                <Button variant="ghost" onClick={() => openRuns(item)}>
                  运行历史
                </Button>
                <Button variant="ghost" onClick={() => openEdit(item)}>
                  编辑
                </Button>
                <Button variant="ghost" onClick={() => void toggle(item)}>
                  {item.enabled ? "停用" : "启用"}
                </Button>
                <Button variant="danger" onClick={() => setConfirmDelete(item)}>
                  删除
                </Button>
              </div>
            </div>
          </Card>
        ))}
      </div>

      <Modal
        open={editing !== null}
        title={editing === "new" ? "新建自动化" : "编辑自动化"}
        onClose={() => setEditing(null)}
        footer={
          <>
            <Button onClick={() => setEditing(null)}>取消</Button>
            <Button variant="primary" busy={busy === "save"} onClick={() => void save()}>
              保存
            </Button>
          </>
        }
        large
      >
        <div className="fx-col fx-gap-3">
          <label>
            <div className="fx-t">名称</div>
            <Input
              aria-label="自动化名称"
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              placeholder="例如：每日依赖审计"
            />
          </label>
          <label>
            <div className="fx-t">执行 Agent</div>
            <select
              aria-label="执行 Agent"
              value={form.agent}
              onChange={(event) => setForm({ ...form, agent: event.target.value })}
            >
              {AGENT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            <div className="fx-t">提示词</div>
            <Textarea
              aria-label="提示词"
              rows={4}
              value={form.prompt}
              onChange={(event) => setForm({ ...form, prompt: event.target.value })}
              placeholder="描述这次任务要做什么"
            />
          </label>
          <label>
            <div className="fx-t">工作目录</div>
            <Input
              aria-label="工作目录"
              value={form.working_directory}
              onChange={(event) =>
                setForm({ ...form, working_directory: event.target.value })
              }
              placeholder="留空使用默认工作区；运行时作为任务 cwd"
            />
          </label>
          <div>
            <div className="fx-t">触发方式</div>
            <Segmented
              value={form.trigger}
              options={[
                { value: "scheduled", label: "定时" },
                { value: "manual", label: "仅手动" },
              ]}
              onChange={(value) => setForm({ ...form, trigger: value })}
            />
          </div>
          {form.trigger === "scheduled" ? (
            <div className="fx-col fx-gap-2">
              <Segmented
                value={form.kind}
                options={[
                  { value: "daily", label: "每天" },
                  { value: "weekdays", label: "每个工作日" },
                  { value: "weekly", label: "每周某日" },
                ]}
                onChange={(value) => setForm({ ...form, kind: value })}
              />
              <div style={{ display: "flex", gap: 8 }}>
                <label>
                  <div className="fx-t">时间</div>
                  <Input
                    aria-label="运行时间"
                    type="time"
                    value={form.time}
                    onChange={(event) => setForm({ ...form, time: event.target.value })}
                  />
                </label>
                {form.kind === "weekly" ? (
                  <label>
                    <div className="fx-t">星期</div>
                    <select
                      aria-label="星期"
                      value={form.weekday}
                      onChange={(event) =>
                        setForm({ ...form, weekday: Number(event.target.value) })
                      }
                    >
                      {["一", "二", "三", "四", "五", "六", "日"].map((label, index) => (
                        <option key={label} value={index}>
                          周{label}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
              </div>
              <div className="fx-d">时区：{localTimezone()}（创建时保存，之后不偷偷改）</div>
            </div>
          ) : null}
          <div>
            <div className="fx-t">权限模式</div>
            <PermissionModeSelect
              value={form.permission_mode}
              onChange={(value) => setForm({ ...form, permission_mode: value })}
            />
            {riskNote ? (
              <div role="alert" className="fx-d" style={{ color: "var(--tn-danger)" }}>
                {riskNote}
              </div>
            ) : null}
          </div>
          <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <Switch
              label="启用"
              on={form.enabled}
              onChange={(value) => setForm({ ...form, enabled: value })}
            />
            <span className="fx-d">启用后按定时规则调度；停用后仍可「立即运行」。</span>
          </div>
        </div>
      </Modal>

      <Modal
        open={runsFor !== null}
        title={`${runsFor?.name ?? ""} · 运行历史`}
        onClose={() => setRunsFor(null)}
        footer={<Button onClick={() => setRunsFor(null)}>关闭</Button>}
        large
      >
        {runs.length === 0 ? (
          <p className="fx-d">还没有运行记录。</p>
        ) : (
          <div className="fx-col fx-gap-2">
            {runs.map((run) => (
              <div key={run.id} className="fx-set-row">
                <div className="fx-info">
                  <div className="fx-t">
                    {RUN_LABELS[run.status] ?? run.status} · {formatTime(run.started_at)}
                  </div>
                  <div className="fx-d">
                    {run.reason || (run.trigger === "scheduled" ? "定时触发" : "立即运行")}
                  </div>
                </div>
                <div className="fx-ctl">
                  {run.task_id ? (
                    <Button
                      variant="ghost"
                      onClick={() =>
                        navigate(
                          `${pathFor("solo", location.pathname)}?task=${run.task_id}`,
                        )
                      }
                    >
                      回到那次对话
                    </Button>
                  ) : (
                    <span className="fx-d">无关联对话</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Modal>

      <Modal
        open={confirmDelete !== null}
        title="删除自动化"
        onClose={() => setConfirmDelete(null)}
        footer={
          <>
            <Button onClick={() => setConfirmDelete(null)}>取消</Button>
            <Button
              variant="danger"
              onClick={() => confirmDelete && void remove(confirmDelete)}
            >
              确认删除
            </Button>
          </>
        }
      >
        <p style={{ margin: 0, color: "var(--fx-text-2)", fontSize: 13 }}>
          删除后会立即停止调度，列表里不再出现；运行历史仍保留在库里，可在删前先导出需要的内容。
        </p>
      </Modal>
    </>
  );
}
