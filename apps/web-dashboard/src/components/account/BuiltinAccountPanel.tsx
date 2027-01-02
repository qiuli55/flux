import { useCallback, useEffect, useRef, useState } from "react";

import { clearAuth, FLUX_AUTH_CHANGED, getAuth, logoutAuth } from "../../api/auth";
import {
  builtinModelActionUrl,
  builtinModelStateLabel,
  builtinModelStateMessage,
  BuiltinModelsError,
  fetchBuiltinModelStatus,
  formatBuiltinBalance,
  type BuiltinModelAction,
  type BuiltinModelStatus,
} from "../../api/builtinModels";
import { toast } from "../../app/toast";
import { Button, Card, SectionTitle } from "../../shell/ui";

export function BuiltinAccountPanel() {
  const [auth, setAuth] = useState(getAuth);
  const userKey = auth?.user?.id ?? auth?.user?.username ?? "";
  const [status, setStatus] = useState<BuiltinModelStatus | null>(null);
  const [statusOwner, setStatusOwner] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const requestRef = useRef(0);
  const rechargePending = useRef(false);
  const busyRef = useRef(false);

  const refresh = useCallback(async () => {
    if (!userKey || busyRef.current) return;
    const request = ++requestRef.current;
    busyRef.current = true;
    setLoading(true);
    setError("");
    try {
      const result = await fetchBuiltinModelStatus();
      if (request === requestRef.current) {
        setStatus(result);
        setStatusOwner(userKey);
      }
    } catch (reason) {
      if (request !== requestRef.current) return;
      setStatus(null);
      setError(reason instanceof Error ? reason.message : "内置模型状态暂不可用");
      if (reason instanceof BuiltinModelsError && reason.status === 401) clearAuth();
    } finally {
      if (request === requestRef.current) setLoading(false);
      busyRef.current = false;
    }
  }, [userKey]);

  useEffect(() => {
    const sync = () => setAuth(getAuth());
    const storage = (event: StorageEvent) => { if (event.key === "flux.cloud.session") sync(); };
    window.addEventListener(FLUX_AUTH_CHANGED, sync);
    window.addEventListener("storage", storage);
    return () => {
      window.removeEventListener(FLUX_AUTH_CHANGED, sync);
      window.removeEventListener("storage", storage);
    };
  }, []);

  useEffect(() => {
    requestRef.current += 1;
    busyRef.current = false;
    rechargePending.current = false;
    setStatus(null);
    setStatusOwner("");
    setError("");
    setLoading(false);
    if (userKey) void refresh();
    return () => { requestRef.current += 1; };
  }, [userKey, refresh]);

  useEffect(() => {
    const recheck = () => {
      if (!rechargePending.current) return;
      rechargePending.current = false;
      void refresh();
    };
    const visibility = () => { if (document.visibilityState === "visible") recheck(); };
    window.addEventListener("focus", recheck);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      window.removeEventListener("focus", recheck);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [refresh]);

  function openAction(action: BuiltinModelAction) {
    if (!currentStatus) return;
    const url = builtinModelActionUrl(currentStatus, action);
    if (!url) {
      toast("服务端暂未提供有效的操作地址", "error");
      return;
    }
    if (action === "top_up") rechargePending.current = true;
    const opened = window.open(url, "_blank", "noopener,noreferrer");
    if (!opened) {
      rechargePending.current = false;
      toast("浏览器阻止了新窗口，请允许弹出后重试", "error");
    }
  }

  async function signOut() {
    if (loggingOut) return;
    setLoggingOut(true);
    requestRef.current += 1;
    setStatus(null);
    try { await logoutAuth(); }
    catch (reason) { toast(reason instanceof Error ? reason.message : "退出登录失败", "error"); }
    finally { setLoggingOut(false); }
  }

  const currentStatus = statusOwner === userKey ? status : null;
  const currentLoading = loading || Boolean(userKey && !currentStatus && !error);

  return (
    <Card pad>
      <div className="fx-set-group-head">
        <SectionTitle>订阅与账号</SectionTitle>
        <div className="fx-section-sub">Flux 账号统一管理内置模型权益与 New API 额度。</div>
      </div>
      {auth ? (
        <>
          <div className="fx-kv" style={{ marginTop: 12 }}>
            <span className="fx-k">当前账号</span>
            <span className="fx-v">{auth.user?.username || "已登录 Flux"}</span>
            <span className="fx-k">内置模型</span>
            <span className="fx-v">{currentLoading ? "正在查询" : currentStatus ? builtinModelStateLabel(currentStatus) : "暂不可用"}</span>
            <span className="fx-k">可用余额</span>
            <span className="fx-v">{currentLoading ? "正在查询" : currentStatus ? formatBuiltinBalance(currentStatus) : "暂不可用"}</span>
          </div>
          {currentStatus ? <p className="fx-d" role="status">{builtinModelStateMessage(currentStatus)}</p> : null}
          {error ? <p className="fx-d" role="alert">{error}</p> : null}
          <div className="fx-ctl" style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 12 }}>
            {currentStatus && builtinModelActionUrl(currentStatus, "top_up") ? <Button onClick={() => openAction("top_up")} disabled={loading}>充值</Button> : null}
            <Button variant="ghost" onClick={() => void refresh()} busy={loading}>重新查询</Button>
            <Button variant="danger" onClick={() => void signOut()} busy={loggingOut}>退出登录</Button>
          </div>
        </>
      ) : (
        <p className="fx-d">登录 Flux 后自动开通内置模型，无需手动配置模型 Key。</p>
      )}
    </Card>
  );
}
