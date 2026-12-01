/**
 * 创作（R7 的独立入口）：只读列出已有产物（页面 / 文档 / 设计稿投影）。
 *
 * 与文件库完全分开：文件库没有「新建创作」，也不能「保存为创作」；这里只展示
 * 已经存在的创作成品，新建仍走各产物自己的入口。
 */
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "../api/client";
import type { ArtifactItem } from "../api/types";
import { Badge, Button, Card, Empty, PageHead } from "../shell/ui";

const TYPE_LABELS: Record<string, string> = {
  page: "页面",
  doc: "文档",
  design: "设计稿",
};

function errorText(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
}

function formatTime(value: string): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN");
}

export function ArtifactsPage() {
  const [items, setItems] = useState<ArtifactItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setItems(await api.listArtifacts());
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <PageHead
        title="创作"
        desc="这里是与对话产物相关的创作列表；与「文件库」是两个入口，文件库不提供新建创作。"
      >
        <Button variant="ghost" onClick={() => void load()}>
          刷新
        </Button>
      </PageHead>

      {loading ? <Card pad>正在加载创作…</Card> : null}
      {error ? (
        <Card pad>
          <div role="alert">加载失败：{error}</div>
          <Button onClick={() => void load()}>重试</Button>
        </Card>
      ) : null}
      {!loading && !error && items.length === 0 ? (
        <Empty
          icon="layers"
          title="还没有创作成品"
          desc="发布页面或文档后，会出现在这里。"
        />
      ) : null}

      <div className="fx-col fx-gap-2">
        {items.map((item) => (
          <Card key={item.id} pad>
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <div style={{ flex: 1 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <b>{item.title || "未命名创作"}</b>
                  <Badge>{TYPE_LABELS[item.type] ?? item.type}</Badge>
                  <Badge>v{item.version}</Badge>
                </div>
                <div className="fx-d" style={{ marginTop: 4 }}>
                  {item.description || item.summary || "—"} · 更新于 {formatTime(item.updated_at)}
                </div>
              </div>
            </div>
          </Card>
        ))}
      </div>
    </>
  );
}
