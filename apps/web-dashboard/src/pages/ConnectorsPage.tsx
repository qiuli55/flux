/**
 * 连接器：自定义 MCP + 第一批官方远程 MCP 目录。
 *
 * 主路径是标准 MCP OAuth：`oauth/start` → 浏览器授权 → 统一 HTTPS 回调完成换票，
 * 本页只轮询连接器列表直到 connected。Figma 与缺应用凭据的服务展示不可用原因，
 * 不提供连接按钮；手动令牌入口只在后端确认 OAuth 发现不可用时出现（非推荐）。
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api/client";
import type { McpConnector } from "../api/types";
import { Icon } from "../shell/Icon";
import { Badge, Button, Card, Empty, Input, PageHead, SectionTitle } from "../shell/ui";
import {
  actionLabel,
  connectorAction,
  groupConnectors,
  isSafeAuthorizationUrl,
  statusText,
} from "./connectorsLogic";

type Tone = "brand" | "green" | "orange" | "red" | "default";

function toneFor(item: McpConnector): Tone {
  if (item.status === "connected") return "green";
  if (item.status === "needs_reauth" || item.status === "error") return "red";
  if (item.status === "needs_auth") return "orange";
  if (item.status === "unavailable") return "default";
  return "brand";
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "操作失败，请稍后重试";
}

export function ConnectorsPage() {
  const [items, setItems] = useState<McpConnector[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [manualTarget, setManualTarget] = useState<McpConnector | null>(null);

  const load = useCallback(async () => {
    try {
      const page = await api.listMcpConnectors();
      setItems(page.items);
      setError(null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // 授权完成后由后端回调写库：本页轮询到 connected 为止（桌面 / Web 的通用路径）。
  useEffect(() => {
    if (!pendingId) return;
    let ticks = 0;
    const timer = window.setInterval(async () => {
      ticks += 1;
      try {
        const page = await api.listMcpConnectors();
        setItems(page.items);
        const current = page.items.find((item) => item.id === pendingId);
        if (current?.status === "connected") {
          setNotice(`${current.name} 已连接`);
          setPendingId(null);
        } else if (current && (current.status === "needs_reauth" || current.status === "error")) {
          setNotice(current.error ?? "授权未完成，请重试");
          setPendingId(null);
        }
      } catch {
        // 轮询失败不打断用户；下一轮继续
      }
      if (ticks >= 45) {
        setNotice("授权尚未完成；如果已在浏览器里完成，请点击刷新");
        setPendingId(null);
      }
    }, 2_000);
    return () => window.clearInterval(timer);
  }, [pendingId]);

  const startOAuth = useCallback(async (connectorId: string) => {
    setError(null);
    try {
      const start = await api.startMcpOauth(connectorId, "web");
      if (!start.authorization_url) {
        setError("服务端没有返回授权地址，请稍后重试");
        return;
      }
      if (!isSafeAuthorizationUrl(start.authorization_url)) {
        setError("授权地址无效，已阻止打开；请回 Flux 重新发起连接");
        return;
      }
      setAuthUrl(start.authorization_url);
      setPendingId(start.connector_id || connectorId);
      window.open(start.authorization_url, "_blank", "noopener,noreferrer");
      setNotice("已打开授权页；完成授权后本页会自动刷新");
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  const onAction = useCallback(
    async (item: McpConnector) => {
      const action = connectorAction(item);
      if (action === "oauth") {
        await startOAuth(item.id);
      } else if (action === "manual") {
        setManualTarget(item);
      } else if (action === "probe") {
        try {
          const updated = await api.probeMcpConnector(item.id);
          setItems((prev) => prev.map((entry) => (entry.id === updated.id ? updated : entry)));
          setNotice(updated.status === "connected" ? `${updated.name} 已连接` : updated.error ?? "仍未连接");
        } catch (err) {
          setError(errorText(err));
        }
      }
    },
    [startOAuth],
  );

  const disconnect = useCallback(async (item: McpConnector) => {
    const label = item.kind === "custom" ? "移除" : "断开";
    if (!window.confirm(`确定要${label}「${item.name}」吗？断开后所有设备都会失效。`)) return;
    try {
      await api.deleteMcpConnector(item.id);
      setNotice(item.kind === "custom" ? "连接器已移除" : "已断开连接");
      await load();
    } catch (err) {
      setError(errorText(err));
    }
  }, [load]);

  const groups = groupConnectors(items, query);
  const hasAny = items.length > 0;

  return (
    <div className="fx-col fx-gap-4">
      <PageHead
        title="连接器"
        desc="把外部 MCP 服务接入 Flux。OAuth 凭据加密托管在你的 Flux 账号，一端连接、多端可用。"
      >
        <Button icon="refresh" onClick={() => void load()} busy={loading}>刷新</Button>
      </PageHead>

      {notice ? (
        <Card pad className="fx-row fx-gap-2" style={{ alignItems: "center" }}>
          <Icon name="check" />
          <span style={{ fontSize: 12.5 }}>{notice}</span>
          <button className="fx-btn fx-sm" style={{ marginLeft: "auto" }} onClick={() => setNotice(null)}>知道了</button>
        </Card>
      ) : null}
      {error ? (
        <Card pad className="fx-row fx-gap-2" style={{ alignItems: "center" }}>
          <Icon name="bell" />
          <span style={{ fontSize: 12.5, color: "var(--fx-red)" }}>{error}</span>
          <button className="fx-btn fx-sm" style={{ marginLeft: "auto" }} onClick={() => setError(null)}>关闭</button>
        </Card>
      ) : null}
      {authUrl ? (
        <Card pad>
          <div style={{ fontSize: 12.5 }}>
            如果没有自动打开授权页，请
            <a href={authUrl} target="_blank" rel="noreferrer" style={{ margin: "0 4px" }}>点击这里</a>
            完成授权。
          </div>
        </Card>
      ) : null}

      <Card pad className="fx-row fx-gap-2" style={{ alignItems: "center" }}>
        <Input
          icon="search"
          placeholder="搜索连接器"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <Button icon="plus" onClick={() => setAddOpen(true)}>添加自定义连接器</Button>
      </Card>

      {addOpen ? (
        <AddConnectorCard
          onCancel={() => setAddOpen(false)}
          onDone={async (item, manual) => {
            setAddOpen(false);
            await load();
            if (manual) {
              setManualTarget(item);
            } else if (item.status === "needs_auth") {
              await startOAuth(item.id);
            } else if (item.status === "connected") {
              setNotice(`${item.name} 已连接`);
            }
          }}
        />
      ) : null}

      {manualTarget ? (
        <ManualTokenCard
          item={manualTarget}
          onCancel={() => setManualTarget(null)}
          onDone={async () => {
            setManualTarget(null);
            setNotice("令牌已保存，连接器已连接");
            await load();
          }}
        />
      ) : null}

      {loading && !hasAny ? <Empty icon="puzzle" title="正在读取连接器…" /> : null}
      {!loading && !hasAny ? <Empty icon="puzzle" title="还没有连接器" desc="添加一个自定义 MCP，或从下方目录开始。" /> : null}

      <ConnectorSection title="已连接" items={groups.connected} onAction={onAction} onDisconnect={disconnect} />
      <ConnectorSection title="需要处理" items={groups.needsAttention} onAction={onAction} onDisconnect={disconnect} />
      <ConnectorSection title="可连接" items={groups.available} onAction={onAction} onDisconnect={disconnect} />
      <ConnectorSection title="暂不可用" items={groups.unavailable} onAction={onAction} onDisconnect={disconnect} />

      <div style={{ fontSize: 11, color: "var(--fx-text-3)", padding: "4px 2px 16px" }}>
        第三方名称仅用于标识所连接的服务，不代表 Flux 与其存在隶属或背书关系。
      </div>
    </div>
  );
}

function ConnectorSection({
  title,
  items,
  onAction,
  onDisconnect,
}: {
  title: string;
  items: McpConnector[];
  onAction: (item: McpConnector) => void | Promise<void>;
  onDisconnect: (item: McpConnector) => void | Promise<void>;
}) {
  if (items.length === 0) return null;
  return (
    <div className="fx-col fx-gap-2">
      <SectionTitle>{title}</SectionTitle>
      <div className="fx-col fx-gap-2">
        {items.map((item) => {
          const action = connectorAction(item);
          return (
            <Card key={item.id} pad className="fx-row fx-gap-3" style={{ alignItems: "center" }}>
              <div className="fx-col" style={{ minWidth: 0, flex: 1 }}>
                <div className="fx-row fx-gap-2" style={{ alignItems: "center" }}>
                  <span style={{ fontWeight: 600 }}>{item.name}</span>
                  <Badge tone={toneFor(item)} dot>{statusText(item)}</Badge>
                  {item.kind === "custom" ? <Badge tone="default">自定义</Badge> : null}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--fx-text-3)", marginTop: 3 }}>
                  {item.status === "connected" && item.tools.length > 0
                    ? `${item.description} · ${item.tools.length} 个工具`
                    : statusText(item)}
                </div>
              </div>
              {action === "github" ? (
                <span style={{ fontSize: 11.5, color: "var(--fx-text-3)" }}>请在手机或桌面端连接 GitHub</span>
              ) : null}
              {action !== "none" && action !== "github" ? (
                <Button size="sm" icon={action === "probe" ? "refresh" : "plug"} onClick={() => void onAction(item)}>
                  {actionLabel(action, item)}
                </Button>
              ) : null}
              {item.status === "connected" && item.id !== "github" ? (
                <Button size="sm" variant="ghost" onClick={() => void onDisconnect(item)}>
                  {item.kind === "custom" ? "移除" : "断开"}
                </Button>
              ) : null}
            </Card>
          );
        })}
      </div>
    </div>
  );
}

function AddConnectorCard({
  onCancel,
  onDone,
}: {
  onCancel: () => void;
  onDone: (item: McpConnector, manual: boolean) => void | Promise<void>;
}) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!name.trim() || !url.trim()) {
      setError("请填写连接器名称和服务器 URL");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const item = await api.addMcpConnector({ name: name.trim(), url: url.trim(), client_kind: "web" });
      await onDone(item, item.manual_token_allowed === true && item.status !== "connected");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card pad className="fx-col fx-gap-2">
      <SectionTitle>添加自定义 MCP 连接器</SectionTitle>
      <Input placeholder="名称（例如：我的 MCP）" value={name} onChange={(e) => setName(e.target.value)} />
      <Input placeholder="服务器 URL（https://example.com/mcp）" value={url} onChange={(e) => setUrl(e.target.value)} />
      <div style={{ fontSize: 11.5, color: "var(--fx-text-3)" }}>
        会先做 MCP 握手与 tools/list；需要认证时自动进入标准 OAuth 授权，不会把失败的连接标成已连接。
      </div>
      {error ? <div style={{ fontSize: 12, color: "var(--fx-red)" }}>{error}</div> : null}
      <div className="fx-row fx-gap-2">
        <Button busy={busy} onClick={() => void submit()}>添加并连接</Button>
        <Button variant="ghost" onClick={onCancel}>取消</Button>
      </div>
    </Card>
  );
}

function ManualTokenCard({
  item,
  onCancel,
  onDone,
}: {
  item: McpConnector;
  onCancel: () => void;
  onDone: () => void | Promise<void>;
}) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    ref.current?.focus();
  }, []);

  const submit = async () => {
    if (!token.trim()) {
      setError("请填写访问令牌");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.addMcpConnector({
        name: item.name,
        url: item.url ?? "",
        auth_mode: "manual",
        access_token: token.trim(),
        client_kind: "web",
      });
      await onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card pad className="fx-col fx-gap-2">
      <SectionTitle>手动填写访问令牌（不推荐）</SectionTitle>
      <div style={{ fontSize: 12 }}>
        {item.name} 无法自动完成 OAuth 发现。手动令牌不是推荐路径；令牌会加密保存到你的 Flux 账号，
        不会出现在列表或日志里。
      </div>
      <input
        ref={ref}
        className="fx-input"
        type="password"
        placeholder="访问令牌"
        value={token}
        onChange={(event) => setToken(event.target.value)}
      />
      {error ? <div style={{ fontSize: 12, color: "var(--fx-red)" }}>{error}</div> : null}
      <div className="fx-row fx-gap-2">
        <Button busy={busy} onClick={() => void submit()}>保存令牌并连接</Button>
        <Button variant="ghost" onClick={onCancel}>取消</Button>
      </div>
    </Card>
  );
}
