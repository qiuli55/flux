import { useEffect } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "../../app/toast";
import { Icon } from "../../shell/Icon";

export function DesktopUpdateButton() {
  const { checkDesktopUpdate, downloadDesktopUpdate } = window.fluxDesktop ?? {};
  const enabled = Boolean(checkDesktopUpdate && downloadDesktopUpdate);
  const { data: update, refetch } = useQuery({
    queryKey: ["desktop-update"],
    queryFn: async () => (await checkDesktopUpdate?.()) ?? null,
    enabled,
    staleTime: 15 * 60_000,
    refetchInterval: 30 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const download = useMutation({
    mutationFn: async () => { await downloadDesktopUpdate?.(); },
    onSuccess: () => toast("已在浏览器打开更新下载"),
    onError: () => toast("无法打开更新下载，请重试", "error"),
  });

  useEffect(() => {
    if (!enabled) return;
    const checkOnFocus = () => { void refetch(); };
    window.addEventListener("focus", checkOnFocus);
    return () => window.removeEventListener("focus", checkOnFocus);
  }, [enabled, refetch]);

  if (!enabled || !update) return null;
  const label = `下载 Flux ${update.version} 更新`;
  return (
    <button type="button" className="desktop-footer-button desktop-update-button"
      aria-label={label} title={label} disabled={download.isPending}
      onClick={() => download.mutate()}>
      <span className="desktop-update-icon" aria-hidden="true"><Icon name="download" /></span>
      <span><strong>下载更新</strong><small>{update.version}</small></span>
    </button>
  );
}
