import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { AgentLifecycleJob } from "../../api/types";
import { Button, Card } from "../../shell/ui";

const agents = [
  { id: "codex", name: "Codex" },
  { id: "claude-code", name: "Claude Code" },
  { id: "opencode", name: "OpenCode" },
] as const;

export function AgentInstallPanel() {
  const client = useQueryClient();
  const [jobId, setJobId] = useState<string>();
  const [jobAction, setJobAction] = useState<"install" | "connect" | "scan">("scan");
  const installations = useQuery({ queryKey: ["agent-installations"], queryFn: api.listInstallations });
  const job = useQuery({
    queryKey: ["agent-install-job", jobId],
    queryFn: () => api.getAgentLifecycleJob(jobId!),
    enabled: Boolean(jobId),
    retry: 2,
    refetchInterval: (query) => query.state.data?.settled || query.state.status === "error" ? false : 1_500,
  });
  useEffect(() => {
    if (job.data?.status === "succeeded") void client.invalidateQueries({ queryKey: ["agent-installations"] });
  }, [job.data?.job_id, job.data?.status, client]);
  const action = useMutation({
    mutationFn: async (input: { kind: "install" | "connect" | "scan"; agent?: string }) => {
      if (input.kind === "scan") return api.scanInstallations();
      if (input.kind === "install") return api.installAgent(input.agent!);
      await api.connectInstallation({ agent: input.agent! });
      return api.listInstallations();
    },
    onMutate: (input) => { setJobAction(input.kind); },
    onSuccess: (response) => {
      if (Array.isArray(response)) client.setQueryData(["agent-installations"], response);
      else {
        const running = response as AgentLifecycleJob;
        client.setQueryData(["agent-install-job", running.job_id], running);
        setJobId(running.job_id);
      }
    },
  });
  const busy = action.isPending || Boolean(jobId && !job.data?.settled && !job.isError);
  const detected = new Map(installations.data?.map((row) => [row.name, row]));

  return <Card pad>
    <div className="fx-set-row">
      <div className="fx-info">
        <strong>安装与接入 Agent</strong>
        <div className="fx-d">使用官方安装器。装好后扫描，再接入 Flux。</div>
      </div>
      <Button size="sm" variant="subtle" disabled={busy} onClick={() => action.mutate({ kind: "scan" })}>扫描本机</Button>
    </div>
    {installations.isPending ? <p role="status">正在读取本机安装记录…</p> : null}
    {installations.isError ? <button type="button" onClick={() => void installations.refetch()}>重试读取安装记录</button> : null}
    {action.isError ? <p role="alert">{action.error.message}</p> : null}
    {agents.map(({ id, name }) => {
      const row = detected.get(id);
      const ready = row?.status === "READY";
      const installed = Boolean(row && row.status !== "NOT_INSTALLED");
      return <div className="fx-set-row" key={id}>
        <div className="fx-info"><strong>{name}</strong><div className="fx-d">
          {ready ? "已接入" : installed ? "已安装" : "尚未检测到安装"}{row?.version ? ` · ${row.version}` : ""}
        </div></div>
        {ready ? null : <Button
          size="sm" variant="subtle" disabled={busy || installations.isPending}
          onClick={() => action.mutate({ kind: installed ? "connect" : "install", agent: id })}
        >{installed ? "接入" : "安装"}</Button>}
      </div>;
    })}
    {job.isError ? <p role="alert">{job.error.message} <button type="button" onClick={() => void job.refetch()}>重新读取</button></p> : null}
    {job.data ? <div role="status">
      <strong>{job.data.agent} · {job.data.status === "running" ? "正在安装" : job.data.status === "failed" ? "安装失败" : "安装完成"}</strong>
      {job.data.error ? <p>{job.data.error}</p> : null}
      {job.data.logs.length ? <details><summary>安装日志</summary><pre className="apply-log">{job.data.logs.slice(-40).join("\n")}</pre></details> : null}
      {job.data.status === "succeeded" && jobAction === "install" ? <Button size="sm" variant="subtle" disabled={busy}
        onClick={() => action.mutate({ kind: "scan" })}>扫描并查看接入状态</Button> : null}
    </div> : null}
  </Card>;
}
