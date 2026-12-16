/**
 * 团队模式设置：子 Agent 池（Agent + 模型 + 密钥）与并发上限。
 *
 * 团队模式是**对话级**开关：在 Solo 对话输入栏旁打开后，该对话的主 Agent
 * 才能调用 team.spawn，把可并行的子任务派给这里配置的成员，结果汇总回当前对话。
 */
import { useEffect, useState } from "react";

import { api, ApiError } from "../../api/client";
import type { AgentHandle, TeamMember } from "../../api/types";
import { toast } from "../../app/toast";
import { Button, Card, SectionTitle, Switch } from "../../shell/ui";
import "./team.css";

function blankMember(agents: AgentHandle[]): TeamMember {
  return { agent_id: agents[0]?.id ?? "", model: "", key_id: "", label: "", enabled: true };
}

/** 模型下拉的取值编码：`key_id|model`，原生模型 key_id 为空。 */
function encodeModel(member: TeamMember): string {
  return `${member.key_id}|${member.model}`;
}

export function TeamSettingsPanel() {
  const [agents, setAgents] = useState<AgentHandle[]>([]);
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [maxParallel, setMaxParallel] = useState(4);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        const [settings, handles] = await Promise.all([api.getTeamSettings(), api.listAgents()]);
        setAgents(handles);
        setMembers(settings.members);
        setMaxParallel(settings.max_parallel);
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "团队配置加载失败");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const patch = (index: number, next: Partial<TeamMember>) => {
    setMembers((prev) => prev.map((m, i) => (i === index ? { ...m, ...next } : m)));
  };

  const save = async () => {
    setSaving(true);
    try {
      const usable = members.filter((m) => m.agent_id);
      const settings = await api.updateTeamSettings(usable, maxParallel);
      setMembers(settings.members);
      setMaxParallel(settings.max_parallel);
      toast("团队配置已保存");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card pad>
      <div className="fx-set-group-head">
        <SectionTitle>团队模式 · 子 Agent 池</SectionTitle>
        <div className="fx-section-sub">
          在对话里打开「团队模式」后，主 Agent 会把可并行的子任务派给这些成员，结果汇总回当前对话。
        </div>
      </div>
      {error ? <p className="fx-d">{error}</p> : null}
      {loading ? <p className="fx-d">正在加载团队配置…</p> : null}
      {!loading && agents.length === 0 ? (
        <p className="fx-d">还没有可用的执行 Agent，请先在「执行 Agent」里接入。</p>
      ) : null}

      {!loading &&
        members.map((member, index) => {
          const agent = agents.find((a) => a.id === member.agent_id);
          const nativeModels = agent?.spec.models ?? [];
          const keyModels = agent?.spec.key_models ?? [];
          return (
            <div className="tm-member-edit" key={index}>
              <input
                className="fx-input tm-label"
                value={member.label}
                placeholder="成员称呼（如：研究员）"
                onChange={(e) => patch(index, { label: e.target.value })}
              />
              <select
                className="fx-input"
                value={member.agent_id}
                onChange={(e) => patch(index, { agent_id: e.target.value, model: "", key_id: "" })}
              >
                {agents.length === 0 ? <option value="">选择 Agent</option> : null}
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.spec.name}（{a.spec.runtime || "dsh"}）
                  </option>
                ))}
              </select>
              <select
                className="fx-input"
                value={encodeModel(member)}
                onChange={(e) => {
                  const [keyId, ...rest] = e.target.value.split("|");
                  patch(index, { key_id: keyId, model: rest.join("|") });
                }}
              >
                <option value="|">默认模型</option>
                {nativeModels.map((m) => (
                  <option key={`native-${m}`} value={`|${m}`}>
                    {m}
                  </option>
                ))}
                {keyModels.map((k) => (
                  <option key={`${k.key_id}-${k.model}`} value={`${k.key_id}|${k.model}`}>
                    {k.model} · {k.key_name}
                  </option>
                ))}
              </select>
              <Switch
                label="启用该成员"
                on={member.enabled}
                onChange={(v) => patch(index, { enabled: v })}
              />
              <Button
                variant="ghost"
                icon="trash"
                onClick={() => setMembers((prev) => prev.filter((_, i) => i !== index))}
              >
                删除
              </Button>
            </div>
          );
        })}

      <div className="tm-actions">
        <Button
          variant="ghost"
          onClick={() => setMembers((prev) => [...prev, blankMember(agents)])}
          disabled={agents.length === 0}
        >
          + 添加成员
        </Button>
        <label className="tm-parallel">
          最大并行
          <input
            className="fx-input"
            type="number"
            min={1}
            max={8}
            value={maxParallel}
            onChange={(e) => setMaxParallel(Math.max(1, Math.min(8, Number(e.target.value) || 1)))}
          />
        </label>
        <Button onClick={() => void save()} disabled={saving || loading}>
          {saving ? "保存中…" : "保存团队配置"}
        </Button>
      </div>
    </Card>
  );
}
