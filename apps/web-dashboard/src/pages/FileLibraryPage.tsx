/**
 * 文件库（R7）：对话中用户上传、Agent 生成 / 投递的文档与媒体只读索引。
 *
 * 只读：查看详情、预览、复制路径、回到那次对话、桌面「在文件夹中显示」。
 * 不提供重命名 / 删除 / 移动 / 保存为创作；页面里也没有「新建创作」。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api, ApiError } from "../api/client";
import type { FileLibraryItem } from "../api/types";
import { platform } from "../app/platform";
import { pathFor } from "../app/router";
import { toast } from "../app/toast";
import { Modal } from "../shell/Overlay";
import {
  Badge,
  Button,
  Card,
  Empty,
  Input,
  PageHead,
  SectionTitle,
} from "../shell/ui";

const TYPE_LABELS: Record<string, string> = {
  pdf: "PDF",
  office: "Office",
  image: "图片",
  audio: "音频",
  video: "视频",
};

const SOURCE_LABELS: Record<string, string> = {
  user_upload: "用户上传",
  agent_generated: "Agent 生成",
};

function errorText(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN");
}

export function FileLibraryPage() {
  const [items, setItems] = useState<FileLibraryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [type, setType] = useState("");
  const [source, setSource] = useState("");
  const [agent, setAgent] = useState("");
  const [keyword, setKeyword] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [detail, setDetail] = useState<FileLibraryItem | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewKind, setPreviewKind] = useState<string>("");
  const [previewBusy, setPreviewBusy] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setItems(
        await api.listFileLibrary({
          type: type || undefined,
          source: source || undefined,
          agent: agent || undefined,
          q: keyword.trim() || undefined,
          since: since || undefined,
          until: until || undefined,
        }),
      );
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, [type, source, agent, keyword, since, until]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(
    () => () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    },
    [previewUrl],
  );

  const agentOptions = useMemo(
    () => Array.from(new Set(items.map((item) => item.agent).filter(Boolean) as string[])),
    [items],
  );

  const openPreview = async (item: FileLibraryItem) => {
    setPreviewBusy(true);
    try {
      const blob = await api.previewFileLibrary(item.id);
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setPreviewUrl(URL.createObjectURL(blob));
      setPreviewKind(item.type);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setPreviewBusy(false);
    }
  };

  const copyPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path);
      toast("路径已复制");
    } catch {
      toast("复制失败，请手动选择路径", "error");
    }
  };

  const reveal = async (path: string) => {
    const bridge = window.fluxDesktop;
    if (!platform.isDesktop || !bridge?.showItemInFolder) {
      toast("仅桌面端支持「在文件夹中显示」", "error");
      return;
    }
    try {
      await bridge.showItemInFolder(path);
    } catch (err) {
      toast(errorText(err), "error");
    }
  };

  return (
    <>
      <PageHead
        title="文件库"
        desc="你在对话里附上的文件，以及 Agent 写出 / 投递的文档与媒体；只读索引，不移动、不复制源文件。"
      />

      <Card pad>
        <div className="fx-set-group-head">
          <SectionTitle>筛选</SectionTitle>
          <div className="fx-section-sub">默认按最近见到时间倒序。</div>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
          <select aria-label="类型筛选" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">全部类型</option>
            {Object.entries(TYPE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <select
            aria-label="来源筛选"
            value={source}
            onChange={(e) => setSource(e.target.value)}
          >
            <option value="">全部来源</option>
            {Object.entries(SOURCE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <select aria-label="Agent 筛选" value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="">全部 Agent</option>
            {agentOptions.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
          <Input
            aria-label="搜索文件名或对话"
            placeholder="搜索文件名 / 对话标题"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
          <Input
            aria-label="起始时间"
            type="date"
            value={since}
            onChange={(e) => setSince(e.target.value)}
          />
          <Input
            aria-label="结束时间"
            type="date"
            value={until}
            onChange={(e) => setUntil(e.target.value)}
          />
          <Button variant="ghost" onClick={() => void load()}>
            刷新
          </Button>
        </div>
      </Card>

      {loading ? <Card pad>正在加载文件库…</Card> : null}
      {error ? (
        <Card pad>
          <div role="alert">加载失败：{error}</div>
          <Button onClick={() => void load()}>重试</Button>
        </Card>
      ) : null}

      {!loading && !error && items.length === 0 ? (
        <Empty
          icon="folder"
          title="文件库还是空的"
          desc="在对话里上传文档 / 图片 / 音视频，或让 Agent 投递成品后，这里会出现只读索引。"
        />
      ) : null}

      <div className="fx-col fx-gap-2">
        {items.map((item) => (
          <Card key={item.id} pad>
            <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
              <div style={{ flex: 1 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <b>{item.file_name}</b>
                  <Badge>{TYPE_LABELS[item.type] ?? item.type}</Badge>
                  <Badge tone={item.source === "agent_generated" ? "orange" : "green"}>
                    {SOURCE_LABELS[item.source] ?? item.source}
                  </Badge>
                  {item.missing ? <Badge tone="orange">缺失</Badge> : null}
                </div>
                <div className="fx-d" style={{ marginTop: 4 }}>
                  {item.task_title ? `对话：${item.task_title} · ` : ""}
                  {item.agent ? `Agent：${item.agent} · ` : ""}
                  最近见到：{formatTime(item.last_seen_at)}
                </div>
                <div className="fx-d fx-ellipsis" title={item.path}>
                  {item.path}
                </div>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                <Button variant="ghost" onClick={() => setDetail(item)}>
                  查看详情
                </Button>
                <Button
                  variant="ghost"
                  disabled={item.missing}
                  busy={previewBusy}
                  onClick={() => {
                    setDetail(item);
                    void openPreview(item);
                  }}
                >
                  打开预览
                </Button>
                <Button variant="ghost" onClick={() => void copyPath(item.path)}>
                  复制路径
                </Button>
                {item.task_id ? (
                  <Button
                    variant="ghost"
                    onClick={() =>
                      navigate(`${pathFor("solo", location.pathname)}?task=${item.task_id}`)
                    }
                  >
                    回到那次对话
                  </Button>
                ) : null}
              </div>
            </div>
          </Card>
        ))}
      </div>

      <Modal
        open={detail !== null}
        title={detail?.file_name ?? "文件详情"}
        onClose={() => setDetail(null)}
        footer={
          <>
            <Button onClick={() => setDetail(null)}>关闭</Button>
            {detail?.task_id ? (
              <Button
                variant="primary"
                onClick={() =>
                  navigate(`${pathFor("solo", location.pathname)}?task=${detail.task_id}`)
                }
              >
                回到那次对话
              </Button>
            ) : null}
          </>
        }
        large
      >
        {detail ? (
          <div className="fx-col fx-gap-2">
            <div className="fx-kv">
              <span className="fx-k">类型</span>
              <span className="fx-v">{TYPE_LABELS[detail.type] ?? detail.type}</span>
              <span className="fx-k">来源</span>
              <span className="fx-v">{SOURCE_LABELS[detail.source] ?? detail.source}</span>
              <span className="fx-k">经手 Agent</span>
              <span className="fx-v">{detail.agent || "—"}</span>
              <span className="fx-k">最近见到</span>
              <span className="fx-v">{formatTime(detail.last_seen_at)}</span>
              <span className="fx-k">路径</span>
              <span className="fx-v fx-ellipsis" title={detail.path}>
                {detail.path}
              </span>
            </div>
            {detail.missing ? (
              <div role="alert" className="fx-d">
                {detail.missing_reason ||
                  "源文件已不在磁盘上；记录仍保留，但无法打开预览或在文件夹中显示。"}
              </div>
            ) : null}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <Button
                variant="ghost"
                disabled={detail.missing}
                busy={previewBusy}
                onClick={() => void openPreview(detail)}
              >
                打开预览
              </Button>
              <Button variant="ghost" onClick={() => void copyPath(detail.path)}>
                复制路径
              </Button>
              {platform.isDesktop ? (
                <Button
                  variant="ghost"
                  disabled={detail.missing || !window.fluxDesktop?.showItemInFolder}
                  onClick={() => void reveal(detail.path)}
                >
                  在文件夹中显示
                </Button>
              ) : (
                <span className="fx-d">在文件夹中显示仅桌面可用</span>
              )}
            </div>
            {previewUrl ? (
              <div
                style={{
                  border: "1px solid var(--fx-line, #e5e5e0)",
                  borderRadius: 10,
                  padding: 8,
                }}
              >
                {previewKind === "image" ? (
                  <img src={previewUrl} alt={detail.file_name} style={{ maxWidth: "100%" }} />
                ) : previewKind === "audio" ? (
                  <audio controls src={previewUrl} style={{ width: "100%" }} />
                ) : previewKind === "video" ? (
                  <video controls src={previewUrl} style={{ width: "100%" }} />
                ) : (
                  <iframe title="文件预览" src={previewUrl} style={{ width: "100%", height: 420 }} />
                )}
              </div>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </>
  );
}
