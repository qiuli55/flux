/**
 * 创作分区（Web + Electron 桌面端共用）：
 * 严格划分三大创作区，各区职责清晰、严禁串区：
 * 1. 交互页面（page）：可运行单文件 HTML / 3D / WebGL / Canvas / 动画 / 交互组件（沙箱直接运行）
 * 2. 设计稿 / 画布（design）：Luma 设计工作室静态视觉稿、UI 布局与多屏画板（只读投影）
 * 3. 文档（doc）：Markdown 报告、方案、规格与说明文档（富文本阅读）
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, ApiError } from "../api/client";
import type { ArtifactItem } from "../api/types";
import {
  InteractiveHtmlSandbox,
  RichMarkdownView,
} from "../components/generative/GenerativeWidgets";
import { Badge, Button, Card, Empty, PageHead } from "../shell/ui";
import "./artifacts-page.css";

type ZoneId = "page" | "design" | "doc";
type ZoneFilter = "all" | ZoneId;

interface ZoneMeta {
  id: ZoneId;
  title: string;
  badge: string;
  desc: string;
  boundary: string;
  emptyHint: string;
}

export const CREATION_ZONES: readonly [ZoneMeta, ZoneMeta, ZoneMeta] = [
  {
    id: "page",
    title: "交互页面",
    badge: "可运行",
    desc: "可运行的单文件网页、3D / WebGL / Three.js / Canvas 场景、动画、仪表盘与生成式交互组件。",
    boundary: "对应工具：artifact.publish(type=page) · 点击即可在沙箱中实时运行",
    emptyHint: "让 Agent 制作 3D 交互网页、演示页面或小工具后，会出现在这里。",
  },
  {
    id: "design",
    title: "设计稿 / 画布",
    badge: "静态视觉稿",
    desc: "静态 UI 视觉稿、多屏画板、线框图与设计系统，由 Luma 设计工作室维护并投影到此。",
    boundary: "对应工具：design.* + design.share · 仅放视觉画布，不混放可运行网页",
    emptyHint: "在设计工作室或通过 design.* 创建设计稿后，会同步投影到这里。",
  },
  {
    id: "doc",
    title: "文档",
    badge: "Markdown",
    desc: "结构化技术方案、分析报告、规格说明与复盘文档，支持表格、清单与代码块阅读。",
    boundary: "对应工具：artifact.publish(type=doc) · 专注长文与结构化阅读",
    emptyHint: "发布 Markdown 报告或方案文档后，会出现在这里。",
  },
] as const;

const ZONE_MAP: Record<ZoneId, ZoneMeta> = {
  page: CREATION_ZONES[0],
  design: CREATION_ZONES[1],
  doc: CREATION_ZONES[2],
};

function normalizeZone(type: string): ZoneId {
  if (type === "page") return "page";
  if (type === "design") return "design";
  return "doc";
}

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
  const [zone, setZone] = useState<ZoneFilter>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [previewContent, setPreviewContent] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await api.listArtifacts();
      setItems(next);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const counts = useMemo(() => {
    const c: Record<ZoneId, number> = { page: 0, design: 0, doc: 0 };
    for (const item of items) {
      c[normalizeZone(item.type)] += 1;
    }
    return c;
  }, [items]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((item) => {
      const z = normalizeZone(item.type);
      if (zone !== "all" && z !== zone) return false;
      if (!q) return true;
      return (
        (item.title || "").toLowerCase().includes(q) ||
        (item.description || "").toLowerCase().includes(q) ||
        (item.summary || "").toLowerCase().includes(q)
      );
    });
  }, [items, zone, query]);

  const grouped = useMemo(() => {
    const zonesToShow: ZoneId[] = zone === "all" ? ["page", "design", "doc"] : [zone];
    return zonesToShow.map((z) => ({
      meta: ZONE_MAP[z],
      items: filtered.filter((it) => normalizeZone(it.type) === z),
    }));
  }, [filtered, zone]);

  const selectedItem = useMemo(
    () => items.find((it) => it.id === selectedId) ?? null,
    [items, selectedId],
  );

  const openItem = useCallback(async (item: ArtifactItem) => {
    setSelectedId(item.id);
    setPreviewError(null);
    const z = normalizeZone(item.type);
    if (z === "design") {
      setPreviewContent(null);
      setPreviewLoading(false);
      return;
    }
    setPreviewLoading(true);
    setPreviewContent(null);
    try {
      const detail = await api.getArtifactContent(item.id);
      setPreviewContent(typeof detail.content === "string" ? detail.content : "");
    } catch (err) {
      setPreviewError(errorText(err));
    } finally {
      setPreviewLoading(false);
    }
  }, []);

  return (
    <>
      <PageHead
        title="创作分区"
        desc="按「交互页面 / 设计稿画布 / 文档」严格分区展示对话产物，各区职责清晰、互不串区。"
      >
        <Button variant="ghost" onClick={() => void load()}>
          刷新
        </Button>
      </PageHead>

      {/* 三大分区职责总览卡片 */}
      <section className="fx-art-zones" aria-label="创作分区职责说明">
        {CREATION_ZONES.map((meta) => (
          <button
            key={meta.id}
            type="button"
            className="fx-art-zone-card"
            data-active={zone === meta.id}
            onClick={() => setZone((prev) => (prev === meta.id ? "all" : meta.id))}
          >
            <div className="fx-art-zone-head">
              <strong>{meta.title}</strong>
              <span className="fx-art-zone-count">{counts[meta.id]}</span>
            </div>
            <div className="fx-art-zone-desc">{meta.desc}</div>
            <div className="fx-art-zone-boundary">{meta.boundary}</div>
          </button>
        ))}
      </section>

      {/* 分区切换 + 搜索 */}
      <div className="fx-art-controls">
        <div className="fx-art-tabs" role="tablist" aria-label="筛选创作分区">
          <button
            type="button"
            role="tab"
            aria-selected={zone === "all"}
            className="fx-art-tab"
            data-active={zone === "all"}
            onClick={() => setZone("all")}
          >
            全部（按区展示 · {items.length}）
          </button>
          {CREATION_ZONES.map((meta) => (
            <button
              key={meta.id}
              type="button"
              role="tab"
              aria-selected={zone === meta.id}
              className="fx-art-tab"
              data-active={zone === meta.id}
              onClick={() => setZone(meta.id)}
            >
              {meta.title}（{counts[meta.id]}）
            </button>
          ))}
        </div>
        <input
          type="search"
          className="fx-art-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索标题或简介…"
          aria-label="搜索创作成品"
        />
      </div>

      {loading ? <Card pad>正在加载创作分区…</Card> : null}
      {error ? (
        <Card pad>
          <div role="alert">加载失败：{error}</div>
          <Button onClick={() => void load()}>重试</Button>
        </Card>
      ) : null}

      {!loading && !error && filtered.length === 0 ? (
        <Empty
          icon="layers"
          title={zone === "all" ? "还没有创作成品" : `${ZONE_MAP[zone].title}区暂无内容`}
          desc={
            zone === "all"
              ? "交互页面（含 3D / WebGL）、设计稿画布、Markdown 文档将按区归类展示在这里。"
              : ZONE_MAP[zone].emptyHint
          }
        />
      ) : null}

      {!loading && !error && filtered.length > 0 ? (
        <div className="fx-art-layout">
          {/* 左侧：严格按区归类的列表 */}
          <div>
            {grouped.map(({ meta, items: zoneItems }) => {
              if (zone === "all" && zoneItems.length === 0) return null;
              return (
                <section
                  key={meta.id}
                  className="fx-art-section"
                  aria-label={`${meta.title}区`}
                >
                  <div className="fx-art-section-head">
                    <h3>
                      {meta.title}（{zoneItems.length}）
                    </h3>
                    <span>{meta.badge}</span>
                  </div>
                  <div className="fx-col fx-gap-2">
                    {zoneItems.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className="fx-art-item-btn"
                        data-selected={selectedId === item.id}
                        onClick={() => void openItem(item)}
                      >
                        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                          <b>{item.title || "未命名创作"}</b>
                          <Badge>{meta.title}</Badge>
                          <Badge>v{item.version}</Badge>
                        </div>
                        <div className="fx-d">
                          {item.description || item.summary || "—"} · 更新于 {formatTime(item.updated_at)}
                        </div>
                      </button>
                    ))}
                  </div>
                </section>
              );
            })}
          </div>

          {/* 右侧：分区实时预览器 */}
          <div className="fx-art-inspector">
            {selectedItem ? (
              <Card pad>
                <div className="fx-art-inspector-meta">
                  <strong>{selectedItem.title || "未命名创作"}</strong>
                  <Badge>{ZONE_MAP[normalizeZone(selectedItem.type)].title}</Badge>
                  <Badge>v{selectedItem.version}</Badge>
                </div>
                {(selectedItem.description || selectedItem.summary) && (
                  <p className="fx-d" style={{ marginTop: 0 }}>
                    {selectedItem.description || selectedItem.summary}
                  </p>
                )}

                {normalizeZone(selectedItem.type) === "design" ? (
                  <div style={{ padding: "12px 0" }}>
                    <p style={{ margin: "0 0 8px" }}>
                      该条目属于 <b>设计稿 / 画布区</b>（静态视觉稿投影），由 Luma 设计工作室维护。
                    </p>
                    <p className="fx-d" style={{ margin: 0 }}>
                      需要可运行的 3D / WebGL / 交互网页时，请在对话中让 Agent 发布到「交互页面」区，不要与设计画布混用。
                    </p>
                  </div>
                ) : previewLoading ? (
                  <p className="fx-d">正在加载预览内容…</p>
                ) : previewError ? (
                  <div>
                    <p role="alert">加载预览失败：{previewError}</p>
                    <Button onClick={() => void openItem(selectedItem)}>重试</Button>
                  </div>
                ) : previewContent !== null ? (
                  normalizeZone(selectedItem.type) === "page" ? (
                    <InteractiveHtmlSandbox
                      title={selectedItem.title || "交互页面"}
                      html={previewContent}
                      height={520}
                    />
                  ) : (
                    <RichMarkdownView content={previewContent} />
                  )
                ) : null}
              </Card>
            ) : (
              <Card pad>
                <strong>选择一个创作成品开始预览</strong>
                <p className="fx-d" style={{ marginTop: 6, marginBottom: 0 }}>
                  点击左侧「交互页面」可直接沙箱运行 3D / WebGL / Canvas / HTML；点击「文档」可富文本阅读；「设计稿 / 画布」独立展示静态视觉稿投影。
                </p>
              </Card>
            )}
          </div>
        </div>
      ) : null}
    </>
  );
}
