/**
 * 设置 → 连接器：连接 GitHub 仓库权限。
 *
 * 流程：后端返回 GitHub 官方授权页 → 新窗口打开 → GitHub 回跳 Flux 统一 HTTPS
 * 回调并由后端换票 → 本页轮询 /github/status 自动变为已连接。浏览器始终拿不到 token。
 */
import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api/client";
import type { GitHubStatus } from "../api/types";
import { toast } from "../app/toast";
import { githubStatusLabel, shouldStopGitHubPolling } from "../pages/githubConnect";
import { Button, Card, SectionTitle } from "../shell/ui";

const POLL_INTERVAL_MS = 2000;
const MAX_POLL_ATTEMPTS = 90;

export function GitHubConnectorCard() {
  const [status, setStatus] = useState<GitHubStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pollRef = useRef<number | null>(null);

  function stopPolling() {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  async function refresh() {
    try {
      const data = await api.githubStatus();
      setStatus(data);
      if (shouldStopGitHubPolling(data)) stopPolling();
    } catch (e) {
      if (e instanceof ApiError) setError(e.message);
    }
  }

  useEffect(() => {
    void refresh();
    return stopPolling;
    // 只在挂载时拉一次；轮询由 connect() 控制。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function connect() {
    setBusy(true);
    setError("");
    // 先同步开一个空窗口保住用户手势，拿到授权地址后再导航。
    const popup = window.open("about:blank", "_blank");
    try {
      const start = await api.startGitHubOAuth("web");
      if (!start.oauth_ready) {
        popup?.close();
        setError("服务端尚未配置 GitHub OAuth App 的 client_secret。");
        return;
      }
      if (!start.authorize_url) {
        popup?.close();
        setError("后端没有返回 GitHub 授权地址，请稍后重试。");
        return;
      }
      if (popup) {
        popup.opener = null;
        popup.location.href = start.authorize_url;
      } else {
        window.location.assign(start.authorize_url);
      }
      stopPolling();
      let attempts = 0;
      pollRef.current = window.setInterval(() => {
        attempts += 1;
        void refresh();
        if (attempts >= MAX_POLL_ATTEMPTS) stopPolling();
      }, POLL_INTERVAL_MS);
      toast("已打开 GitHub 授权页，完成后本页会自动刷新");
    } catch (e) {
      popup?.close();
      if (e instanceof ApiError) setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError("");
    stopPolling();
    try {
      await api.logoutGitHub();
      await refresh();
      toast("已断开 GitHub");
    } catch (e) {
      if (e instanceof ApiError) setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const connected = Boolean(status?.logged_in);
  return (
    <Card pad>
      <div className="fx-set-group-head">
        <SectionTitle>连接 GitHub</SectionTitle>
        <div className="fx-section-sub">
          授权后可在所有已登录 Flux 的设备上读写仓库；令牌加密托管在账号云，不会下发到浏览器。
        </div>
      </div>
      <div className="fx-set-row" style={{ marginTop: 12 }}>
        <div className="fx-info">
          <div className="fx-t">{githubStatusLabel(status)}</div>
          <div className="fx-d">
            {connected
              ? `已授权 scope：${status?.scopes ?? "—"}`
              : "尚未连接 GitHub 账号。点击右侧按钮，在 GitHub 官方页面完成授权。"}
          </div>
        </div>
        <div className="fx-ctl">
          {connected ? (
            <Button variant="danger" icon="trash" busy={busy} onClick={() => void disconnect()}>
              断开 GitHub
            </Button>
          ) : (
            <Button variant="primary" icon="git" busy={busy} onClick={() => void connect()}>
              连接 GitHub
            </Button>
          )}
        </div>
      </div>
      {error ? (
        <div style={{ color: "#e11d48", fontSize: 12, marginTop: 8 }}>{error}</div>
      ) : null}
    </Card>
  );
}
