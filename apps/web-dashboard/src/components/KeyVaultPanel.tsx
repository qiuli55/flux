/**
 * 密钥库面板：加密保存供应商 API Key，供 Agent 的模型通道选用。
 *
 * 列表只展示掩码与元数据；明文只在新建/换 key 的请求体里出现，后端落库即加密。
 */
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "../api/client";
import type {
  ApiKeyCreateRequest,
  ApiKeyEntry,
  ApiKeyUpdateRequest,
  ModelProfile,
} from "../api/types";
import { toast } from "../app/toast";
import { Modal } from "../shell/Overlay";
import {
  Badge,
  Button,
  Card,
  Field,
  Input,
  SectionTitle,
  Switch,
} from "../shell/ui";

type Provider = "deepseek" | "openai" | "openai_compatible" | "anthropic";
type WireApi = "" | "chat" | "responses";

const PROVIDERS: { value: Provider; label: string; defaultUrl: string }[] = [
  {
    value: "deepseek",
    label: "DeepSeek",
    defaultUrl: "https://api.deepseek.com",
  },
  { value: "openai", label: "OpenAI", defaultUrl: "https://api.openai.com/v1" },
  { value: "openai_compatible", label: "OpenAI 兼容", defaultUrl: "" },
  {
    value: "anthropic",
    label: "Anthropic",
    defaultUrl: "https://api.anthropic.com",
  },
];

interface FormState {
  name: string;
  provider: Provider;
  base_url: string;
  anthropic_base_url: string;
  api_key: string;
  modelProfiles: ModelProfile[];
  wire_api: WireApi;
  enabled: boolean;
}

const EMPTY_FORM: FormState = {
  name: "",
  provider: "deepseek",
  base_url: "",
  anthropic_base_url: "",
  api_key: "",
  modelProfiles: [{ id: "" }],
  wire_api: "",
  enabled: true,
};

function providerLabel(provider: string): string {
  return PROVIDERS.find((item) => item.value === provider)?.label ?? provider;
}

export function KeyVaultPanel() {
  const [keys, setKeys] = useState<ApiKeyEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ApiKeyEntry | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ApiKeyEntry | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [updating, setUpdating] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setKeys(await api.listApiKeys());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取密钥库失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setFormError(null);
    setEditing(null);
    setForm(EMPTY_FORM);
    setFormOpen(true);
  };

  const openEdit = (entry: ApiKeyEntry) => {
    setFormError(null);
    setEditing(entry);
    setForm({
      name: entry.name,
      provider: entry.provider as Provider,
      base_url: entry.base_url,
      anthropic_base_url: entry.anthropic_base_url ?? "",
      api_key: "",
      modelProfiles: entry.model_profiles ?? entry.models.map((id) => ({ id })),
      wire_api: (entry.wire_api as WireApi) || "",
      enabled: entry.enabled,
    });
    setFormOpen(true);
  };

  const save = async () => {
    if (saving) return;
    const name = form.name.trim();
    const profiles = form.modelProfiles.map((profile) => ({
      ...profile, id: profile.id.trim(), display_name: profile.display_name?.trim(),
    }));
    const models = profiles.map((profile) => profile.id);
    if (!name) {
      setFormError("请填写密钥名称");
      return;
    }
    if (models.length === 0) {
      setFormError("请添加至少一个模型");
      return;
    }
    const ids = new Set<string>();
    for (const [index, profile] of profiles.entries()) {
      const { id, context_window_tokens: window, context_budget_tokens: budget } = profile;
      const validTokens = (value: number | null | undefined) =>
        value == null || (Number.isSafeInteger(value) && value > 0);
      let error = "";
      if (!id || ids.has(id)) error = "模型 ID 必填且不能重复";
      else if (!validTokens(window) || !validTokens(budget)) error = "窗口和预算必须为正整数";
      else if (window != null && budget != null && budget > window) error = "预算不能超过窗口";
      if (error) {
        setFormError(`第 ${index + 1} 个模型：${error}`);
        return;
      }
      ids.add(id);
    }
    if (!editing && !form.api_key.trim()) {
      setFormError("请填写 API Key");
      return;
    }
    const openaiUrl = form.base_url.trim();
    const acUrl = form.anthropic_base_url.trim();
    if (form.provider === "openai_compatible" && !openaiUrl && !acUrl) {
      setFormError("OpenAI 格式端点和 AC 格式端点至少填写一个");
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      if (editing) {
        const body: ApiKeyUpdateRequest = {
          name,
          provider: form.provider,
          base_url: openaiUrl,
          anthropic_base_url: acUrl,
          models,
          model_profiles: profiles,
          wire_api: form.wire_api,
          enabled: form.enabled,
        };
        if (form.api_key.trim()) body.api_key = form.api_key.trim();
        await api.updateApiKey(editing.id, body);
        toast("已更新密钥");
      } else {
        const body: ApiKeyCreateRequest = {
          name,
          provider: form.provider,
          base_url: openaiUrl,
          anthropic_base_url: acUrl,
          api_key: form.api_key.trim(),
          models,
          model_profiles: profiles,
          wire_api: form.wire_api,
          enabled: form.enabled,
        };
        await api.createApiKey(body);
        toast("已保存密钥");
      }
      setFormOpen(false);
      await load();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const toggleEnabled = async (entry: ApiKeyEntry, enabled: boolean) => {
    if (updating) return;
    setUpdating(entry.id);
    try {
      await api.updateApiKey(entry.id, { enabled });
      setKeys((prev) =>
        prev.map((item) =>
          item.id === entry.id ? { ...item, enabled } : item,
        ),
      );
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "更新失败");
    } finally {
      setUpdating(null);
    }
  };

  const remove = async () => {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteApiKey(deleteTarget.id);
      toast("已删除密钥");
      setDeleteTarget(null);
      await load();
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setDeleting(false);
    }
  };

  const isCompatible = form.provider === "openai_compatible";

  return (
    <>
      <div aria-busy={loading}>
        <Card pad>
          <div
            className="fx-set-group-head"
            style={{ display: "flex", alignItems: "flex-start", gap: 12 }}
          >
            <div style={{ flex: 1 }}>
              <SectionTitle>密钥库</SectionTitle>
              <div className="fx-section-sub">
                密钥加密保存，接口只回末 4 位掩码；Agent
                的模型通道可以直接选用这里的模型。 主密钥在服务器
                ~/.flux/key-vault.key，请一并备份。
              </div>
            </div>
            <Button variant="primary" icon="plus" onClick={openCreate}>
              添加密钥
            </Button>
          </div>

          {error ? (
            <div
              role="alert"
              className="fx-notice fx-error"
              style={{ marginTop: 12 }}
            >
              {error}
              <Button size="sm" onClick={() => void load()}>
                重试
              </Button>
            </div>
          ) : null}

          {loading ? (
            <div className="fx-note" style={{ marginTop: 12 }}>
              正在读取密钥库…
            </div>
          ) : error ? null : keys.length === 0 ? (
            <div className="fx-note" style={{ marginTop: 12 }}>
              还没有密钥。添加一条 DeepSeek / OpenAI / OpenAI 兼容 / Anthropic
              的 key 后， 它登记的模型会出现在对应 Agent 的模型下拉里。
            </div>
          ) : (
            <div className="fx-key-list" style={{ marginTop: 12 }}>
              {keys.map((entry) => (
                <div key={entry.id} className="fx-key-row">
                  <div className="fx-key-main">
                    <div className="fx-key-name">
                      {entry.name}
                      <span style={{ marginLeft: 8 }}>
                        <Badge tone="blue">
                          {providerLabel(entry.provider)}
                        </Badge>
                        {entry.base_url ? (
                          <span style={{ marginLeft: 6 }}>
                            <Badge tone="default">OpenAI</Badge>
                          </span>
                        ) : null}
                        {entry.anthropic_base_url ? (
                          <span style={{ marginLeft: 6 }}>
                            <Badge tone="default">AC</Badge>
                          </span>
                        ) : null}
                        <span style={{ marginLeft: 6 }}>
                          <Badge tone={entry.enabled ? "green" : "default"}>
                            {entry.enabled ? "启用" : "停用"}
                          </Badge>
                        </span>
                      </span>
                    </div>
                    <div className="fx-key-meta">
                      {[
                        entry.base_url ? `OpenAI: ${entry.base_url}` : "",
                        entry.anthropic_base_url
                          ? `AC: ${entry.anthropic_base_url}`
                          : "",
                      ]
                        .filter(Boolean)
                        .join(" · ") || "默认地址"}{" "}
                      · {entry.key_hint}
                    </div>
                    <div className="fx-key-models">
                      {entry.models.map((model) => (
                        <span key={model} className="fx-key-model">
                          {model}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="fx-key-actions">
                    <Switch
                      label={`启用 ${entry.name}`}
                      disabled={updating !== null}
                      on={entry.enabled}
                      onChange={(value) => void toggleEnabled(entry, value)}
                    />
                    <Button
                      size="sm"
                      variant="ghost"
                      icon="edit"
                      onClick={() => openEdit(entry)}
                    >
                      编辑
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      icon="trash"
                      onClick={() => {
                        setDeleteError(null);
                        setDeleteTarget(entry);
                      }}
                    >
                      删除
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      <Modal
        open={formOpen}
        title={editing ? "编辑密钥" : "添加密钥"}
        onClose={() => {
          if (!saving) setFormOpen(false);
        }}
        large
        footer={
          <>
            <Button disabled={saving} onClick={() => setFormOpen(false)}>
              取消
            </Button>
            <Button variant="primary" busy={saving} onClick={() => void save()}>
              {editing ? "保存修改" : "创建"}
            </Button>
          </>
        }
      >
        <div style={{ display: "grid", gap: 12 }}>
          {formError ? (
            <div role="alert" className="fx-notice fx-error">
              {formError}
            </div>
          ) : null}
          <Field
            label="名称"
            required
            hint="用于在模型下拉里区分 key，例如「DeepSeek 官方」"
          >
            <Input
              disabled={saving}
              value={form.name}
              maxLength={128}
              placeholder="DeepSeek 官方"
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
            />
          </Field>

          <Field label="供应商" required>
            <select
              disabled={saving}
              aria-label="供应商"
              className="fx-input"
              value={form.provider}
              onChange={(event) => {
                const provider = event.target.value as Provider;
                const preset =
                  PROVIDERS.find((item) => item.value === provider)
                    ?.defaultUrl ?? "";
                setForm({
                  ...form,
                  provider,
                  base_url: form.base_url.trim() ? form.base_url : preset,
                  wire_api:
                    provider === "openai_compatible" ? form.wire_api : "",
                });
              }}
            >
              {PROVIDERS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </Field>

          <Field label="OpenAI 端点">
            <Input
              disabled={saving}
              value={form.base_url}
              placeholder={
                PROVIDERS.find((item) => item.value === form.provider)
                  ?.defaultUrl || "https://example.com/v1"
              }
              onChange={(event) =>
                setForm({ ...form, base_url: event.target.value })
              }
            />
          </Field>

          <Field label="AC 端点">
            <Input
              disabled={saving}
              value={form.anthropic_base_url}
              placeholder="https://api.anthropic.com"
              onChange={(event) =>
                setForm({ ...form, anthropic_base_url: event.target.value })
              }
            />
          </Field>

          <Field
            label="API Key"
            required={!editing}
            hint={
              editing
                ? "留空表示不修改；填写则覆盖旧 key"
                : "只用于模型通道；落库即加密"
            }
          >
            <Input
              disabled={saving}
              type="password"
              autoComplete="new-password"
              value={form.api_key}
              placeholder={editing ? "留空保持原 key" : "sk-..."}
              onChange={(event) =>
                setForm({ ...form, api_key: event.target.value })
              }
            />
          </Field>

          <fieldset disabled={saving}>
            <legend>模型</legend>
            {form.modelProfiles.map((profile, index) => {
              const update = (patch: Partial<ModelProfile>) => setForm((current) => ({
                ...current,
                modelProfiles: current.modelProfiles.map((item, i) => i === index ? { ...item, ...patch } : item),
              }));
              const setProfiles = (modelProfiles: ModelProfile[]) => setForm({ ...form, modelProfiles });
              return (
                <details key={index} open>
                  <summary>{profile.display_name || profile.id || "新模型"}{index === 0 ? " · 默认" : ""}</summary>
                  <Field label="显示名称">
                    <Input value={profile.display_name ?? ""} maxLength={128}
                      onChange={(event) => update({ display_name: event.target.value })} />
                  </Field>
                  <Field label="模型 ID" required>
                    <Input value={profile.id} maxLength={128}
                      onChange={(event) => update({ id: event.target.value })} />
                  </Field>
                  <Field label="上下文窗口（tokens）">
                    <Input type="number" min={1} step={1} value={profile.context_window_tokens ?? ""}
                      onChange={(event) => update({ context_window_tokens: event.target.value ? Number(event.target.value) : null })} />
                  </Field>
                  <Field label="上下文预算（tokens）">
                    <Input type="number" min={1} step={1} value={profile.context_budget_tokens ?? ""}
                      onChange={(event) => update({ context_budget_tokens: event.target.value ? Number(event.target.value) : null })} />
                  </Field>
                  <Field label="思考模式">
                    <select className="fx-input" value={profile.reasoning_mode ?? "auto"}
                      onChange={(event) => update({ reasoning_mode: event.target.value as ModelProfile["reasoning_mode"], reasoning_levels: null })}>
                      <option value="auto">自动</option><option value="supported">支持</option><option value="unsupported">不支持</option>
                    </select>
                  </Field>
                  {profile.reasoning_mode === "supported" && (
                    <fieldset>
                      <legend>思考档位</legend>
                      {(["none", "low", "medium", "high"] as const).map((level) => (
                        <label key={level}><input type="checkbox" checked={profile.reasoning_levels?.includes(level) ?? false}
                          onChange={(event) => {
                            const levels = profile.reasoning_levels ?? [];
                            const next = event.target.checked ? [...levels, level] : levels.filter((item) => item !== level);
                            update({ reasoning_levels: next.length ? next : null });
                          }} />{{ none: "关闭", low: "低", medium: "中", high: "高" }[level]}</label>
                      ))}
                    </fieldset>
                  )}
                  <fieldset>
                    <legend>输入能力</legend>
                    <label><input type="checkbox" checked={profile.input_modalities == null}
                      onChange={(event) => update({ input_modalities: event.target.checked ? null : ["text"] })} />自动识别</label>
                    {profile.input_modalities != null && (["image", "audio", "video", "file"] as const).map((modality) => (
                      <label key={modality}><input type="checkbox" checked={profile.input_modalities?.includes(modality) ?? false}
                        onChange={(event) => {
                          const modalities = profile.input_modalities ?? ["text"];
                          update({ input_modalities: event.target.checked ? [...modalities, modality] : modalities.filter((item) => item !== modality) });
                        }} />{{ image: "图片", audio: "音频", video: "视频", file: "文件" }[modality]}</label>
                    ))}
                  </fieldset>
                  <button type="button" disabled={index === 0} onClick={() => {
                    const profiles = [...form.modelProfiles];
                    profiles.splice(index - 1, 2, profile, profiles[index - 1]!);
                    setProfiles(profiles);
                  }}>上移</button>
                  <button type="button" onClick={() => setProfiles(form.modelProfiles.filter((_, i) => i !== index))}>删除模型</button>
                </details>
              );
            })}
            <button type="button" disabled={form.modelProfiles.length >= 64}
              onClick={() => setForm({ ...form, modelProfiles: [...form.modelProfiles, { id: "" }] })}>＋ 添加模型</button>
          </fieldset>

          {isCompatible ? (
            <Field label="wire_api" hint="codex 的请求协议；不确定时先用 chat">
              <select
                disabled={saving}
                aria-label="wire_api"
                className="fx-input"
                value={form.wire_api}
                onChange={(event) =>
                  setForm({ ...form, wire_api: event.target.value as WireApi })
                }
              >
                <option value="">自动（chat）</option>
                <option value="chat">chat</option>
                <option value="responses">responses</option>
              </select>
            </Field>
          ) : null}

          <div className="fx-set-row" style={{ borderTop: 0, paddingTop: 0 }}>
            <div className="fx-info">
              <div className="fx-t">启用</div>
              <div className="fx-d">
                停用后不再出现在任何 Agent 的模型下拉里。
              </div>
            </div>
            <div className="fx-ctl">
              <Switch
                disabled={saving}
                label="启用此密钥"
                on={form.enabled}
                onChange={(value) => setForm({ ...form, enabled: value })}
              />
            </div>
          </div>
        </div>
      </Modal>

      <Modal
        open={deleteTarget !== null}
        title="删除密钥"
        onClose={() => {
          if (!deleting) setDeleteTarget(null);
        }}
        footer={
          <>
            <Button disabled={deleting} onClick={() => setDeleteTarget(null)}>
              取消
            </Button>
            <Button
              variant="danger"
              busy={deleting}
              onClick={() => void remove()}
            >
              确认删除
            </Button>
          </>
        }
      >
        {deleteError ? (
          <div role="alert" className="fx-notice fx-error">
            {deleteError}
          </div>
        ) : null}
        <p style={{ margin: 0, color: "var(--fx-text-2)", fontSize: 13 }}>
          删除「{deleteTarget?.name}」后，引用它的任务会回到 Agent
          默认模型；此操作不可撤销。
        </p>
      </Modal>
    </>
  );
}
