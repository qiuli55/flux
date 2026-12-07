/**
 * 生成式 UI 组件库（Web + Electron 桌面端共用）：
 * - InteractiveHtmlSandbox：沙箱运行自包含 HTML / 3D / WebGL / Three.js / Canvas / 交互页面
 * - RichMarkdownView：安全无 raw-HTML 注入的 Markdown 富文本渲染
 * - MetricsWidget / BarChartWidget / DataTableWidget / PlanWidget / ConfirmationWidget
 */
import { useMemo, useState, type ReactNode } from "react";
import "./generative-widgets.css";

type ViewportMode = "desktop" | "tablet" | "mobile";

function detectHtmlCapabilities(html: string): string[] {
  const lower = html.toLowerCase();
  const tags: string[] = [];
  if (lower.includes("webgl") || lower.includes("three") || lower.includes("gl_position")) {
    tags.push("3D / WebGL");
  }
  if (lower.includes("<canvas") || lower.includes("getcontext(")) {
    tags.push("Canvas");
  }
  if (lower.includes("<svg")) {
    tags.push("SVG");
  }
  if (lower.includes("<script")) {
    tags.push("可交互脚本");
  }
  return tags;
}

export function InteractiveHtmlSandbox({
  title,
  html,
  height = 440,
}: {
  title: string;
  html: string;
  height?: number;
}) {
  const [mode, setMode] = useState<"preview" | "source">("preview");
  const [viewport, setViewport] = useState<ViewportMode>("desktop");
  const [reloadNonce, setReloadNonce] = useState(0);
  const [fullscreen, setFullscreen] = useState(false);
  const [copied, setCopied] = useState(false);

  const capabilities = useMemo(() => detectHtmlCapabilities(html), [html]);

  async function copySource() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(html);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      }
    } catch {
      // 忽略无剪贴板权限的环境
    }
  }

  const toolbar = (inModal: boolean) => (
    <div className="fx-gen-toolbar" role="toolbar" aria-label={`${title} 交互控制栏`}>
      <div className="fx-gen-toolbar-group">
        <button
          type="button"
          className="fx-gen-btn"
          data-active={mode === "preview"}
          onClick={() => setMode("preview")}
        >
          实时运行
        </button>
        <button
          type="button"
          className="fx-gen-btn"
          data-active={mode === "source"}
          onClick={() => setMode("source")}
        >
          源码
        </button>
      </div>
      {mode === "preview" && (
        <div className="fx-gen-toolbar-group" aria-label="视口切换">
          {(["desktop", "tablet", "mobile"] as const).map((vp) => (
            <button
              key={vp}
              type="button"
              className="fx-gen-btn"
              data-active={viewport === vp}
              onClick={() => setViewport(vp)}
            >
              {vp === "desktop" ? "桌面" : vp === "tablet" ? "平板" : "手机"}
            </button>
          ))}
        </div>
      )}
      {capabilities.map((cap) => (
        <span key={cap} className="fx-gen-pill" data-tone="accent">
          {cap}
        </span>
      ))}
      <span className="fx-gen-toolbar-spacer" />
      <div className="fx-gen-toolbar-group">
        {mode === "preview" && (
          <button
            type="button"
            className="fx-gen-btn"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            重载
          </button>
        )}
        <button type="button" className="fx-gen-btn" onClick={() => void copySource()}>
          {copied ? "已复制" : "复制源码"}
        </button>
        <button
          type="button"
          className="fx-gen-btn"
          onClick={() => setFullscreen(!inModal)}
        >
          {inModal ? "退出全屏" : "全屏运行"}
        </button>
      </div>
    </div>
  );

  const stage = (inModal: boolean) =>
    mode === "source" ? (
      <pre className="fx-gen-code">{html || "暂无 HTML 内容"}</pre>
    ) : (
      <div className="fx-gen-iframe-stage">
        <iframe
          key={reloadNonce}
          className="fx-gen-iframe"
          data-viewport={viewport}
          style={inModal ? undefined : { height }}
          title={title || "交互页面预览"}
          sandbox="allow-scripts allow-pointer-lock"
          srcDoc={html}
          allow="accelerometer; gyroscope; fullscreen"
        />
      </div>
    );

  return (
    <>
      <div className="fx-gen-box">
        {toolbar(false)}
        {stage(false)}
      </div>
      {fullscreen && (
        <div className="fx-gen-modal-backdrop" role="dialog" aria-modal="true" aria-label={`${title} 全屏运行`}>
          <div className="fx-gen-modal-card">
            {toolbar(true)}
            {stage(true)}
          </div>
        </div>
      )}
    </>
  );
}

// ---- Safe Zero-Dep Markdown Renderer (never injects raw HTML) ----

function renderInline(line: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;
  while ((match = pattern.exec(line)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(line.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(<code key={`${keyPrefix}-c-${idx++}`}>{token.slice(1, -1)}</code>);
    } else if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(<strong key={`${keyPrefix}-b-${idx++}`}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(<em key={`${keyPrefix}-i-${idx++}`}>{token.slice(1, -1)}</em>);
    }
    lastIndex = match.index + token.length;
  }
  if (lastIndex < line.length) {
    nodes.push(line.slice(lastIndex));
  }
  return nodes.length ? nodes : [line];
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(code);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1200);
      }
    } catch {
      // ignore
    }
  }
  return (
    <div className="fx-md-codeblock">
      <div className="fx-md-codeblock-head">
        <span>{lang || "code"}</span>
        <button type="button" className="fx-gen-btn" onClick={() => void copy()}>
          {copied ? "已复制" : "复制"}
        </button>
      </div>
      <pre>{code}</pre>
    </div>
  );
}

export function RichMarkdownView({ content }: { content: string }) {
  const blocks = useMemo(() => {
    const text = content || "";
    if (!text.trim()) {
      return [<p key="empty">暂无正文</p>];
    }
    const lines = text.replace(/\r\n/g, "\n").split("\n");
    const out: ReactNode[] = [];
    let i = 0;
    let key = 0;

    while (i < lines.length) {
      const line = lines[i] ?? "";
      if (!line.trim()) {
        i += 1;
        continue;
      }
      // Fenced code block
      const fence = line.match(/^```([\w-]*)\s*$/);
      if (fence) {
        const lang = fence[1] ?? "";
        const codeLines: string[] = [];
        i += 1;
        while (i < lines.length) {
          const cur = lines[i] ?? "";
          if (cur.startsWith("```")) break;
          codeLines.push(cur);
          i += 1;
        }
        if (i < lines.length) i += 1;
        out.push(<CodeBlock key={`cb-${key++}`} lang={lang} code={codeLines.join("\n")} />);
        continue;
      }
      // Heading
      const heading = line.match(/^(#{1,4})\s+(.+)$/);
      if (heading) {
        const level = (heading[1] ?? "#").length;
        const body = renderInline(heading[2] ?? "", `h-${key}`);
        if (level === 1) out.push(<h1 key={`h-${key++}`}>{body}</h1>);
        else if (level === 2) out.push(<h2 key={`h-${key++}`}>{body}</h2>);
        else if (level === 3) out.push(<h3 key={`h-${key++}`}>{body}</h3>);
        else out.push(<h4 key={`h-${key++}`}>{body}</h4>);
        i += 1;
        continue;
      }
      // Markdown table
      const nextLine = lines[i + 1] ?? "";
      if (
        line.includes("|") &&
        i + 1 < lines.length &&
        /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(nextLine)
      ) {
        const parseRow = (row: string) =>
          row
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((cell) => cell.trim());
        const headers = parseRow(line);
        i += 2;
        const rows: string[][] = [];
        while (i < lines.length) {
          const cur = lines[i] ?? "";
          if (!cur.includes("|") || !cur.trim()) break;
          rows.push(parseRow(cur));
          i += 1;
        }
        out.push(
          <div className="fx-md-table-wrap" key={`tbl-${key++}`}>
            <table className="fx-md-table">
              <thead>
                <tr>
                  {headers.map((h, ci) => (
                    <th key={ci}>{renderInline(h, `th-${key}-${ci}`)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, ri) => (
                  <tr key={ri}>
                    {headers.map((_, ci) => (
                      <td key={ci}>{renderInline(r[ci] ?? "", `td-${key}-${ri}-${ci}`)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>,
        );
        continue;
      }
      // Blockquote
      if (line.startsWith(">")) {
        const quoteLines: string[] = [];
        while (i < lines.length) {
          const cur = lines[i] ?? "";
          if (!cur.startsWith(">")) break;
          quoteLines.push(cur.replace(/^>\s?/, ""));
          i += 1;
        }
        out.push(
          <blockquote key={`bq-${key++}`}>
            {renderInline(quoteLines.join(" "), `bqi-${key}`)}
          </blockquote>,
        );
        continue;
      }
      // Unordered list / checklist
      if (/^\s*[-*]\s+/.test(line)) {
        const items: ReactNode[] = [];
        while (i < lines.length) {
          const cur = lines[i] ?? "";
          if (!/^\s*[-*]\s+/.test(cur)) break;
          const itemText = cur.replace(/^\s*[-*]\s+/, "");
          const check = itemText.match(/^\[([ xX])\]\s+(.+)$/);
          if (check) {
            const done = (check[1] ?? "").toLowerCase() === "x";
            items.push(
              <li key={i} style={{ listStyle: "none", marginLeft: -16 }}>
                <span aria-hidden="true">{done ? "☑ " : "☐ "}</span>
                {renderInline(check[2] ?? "", `chk-${key}-${i}`)}
              </li>,
            );
          } else {
            items.push(<li key={i}>{renderInline(itemText, `li-${key}-${i}`)}</li>);
          }
          i += 1;
        }
        out.push(<ul key={`ul-${key++}`}>{items}</ul>);
        continue;
      }
      // Ordered list
      if (/^\s*\d+\.\s+/.test(line)) {
        const items: ReactNode[] = [];
        while (i < lines.length) {
          const cur = lines[i] ?? "";
          if (!/^\s*\d+\.\s+/.test(cur)) break;
          const itemText = cur.replace(/^\s*\d+\.\s+/, "");
          items.push(<li key={i}>{renderInline(itemText, `oli-${key}-${i}`)}</li>);
          i += 1;
        }
        out.push(<ol key={`ol-${key++}`}>{items}</ol>);
        continue;
      }
      // Paragraph
      const para: string[] = [line];
      i += 1;
      while (i < lines.length) {
        const cur = lines[i] ?? "";
        if (!cur.trim() || /^(#{1,4}\s+|```|>|\s*[-*]\s+|\s*\d+\.\s+)/.test(cur)) break;
        para.push(cur);
        i += 1;
      }
      out.push(<p key={`p-${key++}`}>{renderInline(para.join("\n"), `pi-${key}`)}</p>);
    }
    return out;
  }, [content]);

  return <div className="fx-md">{blocks}</div>;
}

// ---- Structured Generative UI Widgets ----

export interface MetricItem {
  label: string;
  value: string;
  delta?: string;
  trend?: "up" | "down" | "flat";
}

export function MetricsWidget({ items }: { items: MetricItem[] }) {
  if (!items.length) return null;
  return (
    <div className="fx-metrics-grid" role="list" aria-label="关键指标">
      {items.map((item, idx) => (
        <div key={`${item.label}-${idx}`} className="fx-metric-tile" role="listitem">
          <div className="fx-metric-label">{item.label}</div>
          <div className="fx-metric-value">{item.value}</div>
          {item.delta && (
            <div className="fx-metric-delta" data-trend={item.trend ?? "flat"}>
              {item.delta}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export interface BarChartItem {
  label: string;
  value: number;
  unit?: string;
}

export function BarChartWidget({ items }: { items: BarChartItem[] }) {
  if (!items.length) return null;
  const maxVal = Math.max(...items.map((it) => Math.abs(it.value)), 1);
  return (
    <div className="fx-bars" role="list" aria-label="柱状对比图">
      {items.map((item, idx) => {
        const pct = Math.max(4, Math.min(100, Math.round((Math.abs(item.value) / maxVal) * 100)));
        return (
          <div key={`${item.label}-${idx}`} className="fx-bar-row" role="listitem">
            <div className="fx-bar-meta">
              <span>{item.label}</span>
              <strong>
                {item.value}
                {item.unit ?? ""}
              </strong>
            </div>
            <div className="fx-bar-track">
              <div className="fx-bar-fill" style={{ width: `${pct}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function DataTableWidget({
  columns,
  rows,
}: {
  columns: string[];
  rows: string[][];
}) {
  const [query, setQuery] = useState("");
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [asc, setAsc] = useState(true);

  const visibleRows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? rows.filter((row) => row.some((cell) => String(cell).toLowerCase().includes(q)))
      : rows;
    if (sortCol === null) return filtered;
    return [...filtered].sort((a, b) => {
      const av = String(a[sortCol] ?? "");
      const bv = String(b[sortCol] ?? "");
      const an = Number(av);
      const bn = Number(bv);
      const cmp =
        !Number.isNaN(an) && !Number.isNaN(bn) && av.trim() !== "" && bv.trim() !== ""
          ? an - bn
          : av.localeCompare(bv, "zh-CN");
      return asc ? cmp : -cmp;
    });
  }, [rows, query, sortCol, asc]);

  if (!columns.length) return null;
  return (
    <div>
      {rows.length > 3 && (
        <input
          type="search"
          className="fx-table-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="筛选表格数据…"
          aria-label="筛选表格数据"
        />
      )}
      <div className="fx-md-table-wrap">
        <table className="fx-md-table">
          <thead>
            <tr>
              {columns.map((col, idx) => (
                <th
                  key={idx}
                  className="fx-sortable-th"
                  onClick={() => {
                    if (sortCol === idx) setAsc(!asc);
                    else {
                      setSortCol(idx);
                      setAsc(true);
                    }
                  }}
                >
                  {col}
                  {sortCol === idx ? (asc ? " ↑" : " ↓") : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row, ri) => (
              <tr key={ri}>
                {columns.map((_, ci) => (
                  <td key={ci}>{row[ci] ?? "—"}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface PlanStepItem {
  text: string;
  done?: boolean;
}

export function PlanWidget({
  steps,
  files = [],
}: {
  steps: PlanStepItem[];
  files?: string[];
}) {
  const [checked, setChecked] = useState<Record<number, boolean>>(() => {
    const init: Record<number, boolean> = {};
    steps.forEach((s, idx) => {
      if (s.done) init[idx] = true;
    });
    return init;
  });

  if (!steps.length) return null;
  const doneCount = steps.filter((_, idx) => Boolean(checked[idx])).length;
  const pct = Math.round((doneCount / steps.length) * 100);

  return (
    <div>
      <div className="fx-plan-progress">
        <span>
          进度 {doneCount}/{steps.length}（{pct}%）
        </span>
        <div className="fx-bar-track" style={{ flex: 1 }}>
          <div className="fx-bar-fill" style={{ width: `${pct}%` }} />
        </div>
      </div>
      <ul className="fx-plan-list">
        {steps.map((step, idx) => {
          const isDone = Boolean(checked[idx]);
          return (
            <li key={idx} className="fx-plan-item" data-done={isDone}>
              <input
                type="checkbox"
                checked={isDone}
                onChange={() => setChecked((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                aria-label={`步骤 ${idx + 1}：${step.text}`}
              />
              <span>
                {idx + 1}. {step.text}
              </span>
            </li>
          );
        })}
      </ul>
      {files.length > 0 && (
        <div className="fx-plan-files" aria-label="涉及文件">
          {files.map((f) => (
            <span key={f} className="fx-gen-pill">
              {f}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export interface KvItem {
  label: string;
  value: string;
}

export function ConfirmationWidget({ items }: { items: KvItem[] }) {
  if (!items.length) return null;
  return (
    <div className="fx-kv-grid" role="list" aria-label="确认规格">
      {items.map((item, idx) => (
        <div key={`${item.label}-${idx}`} className="fx-kv-item" role="listitem">
          <div className="fx-kv-key">{item.label}</div>
          <div className="fx-kv-val">{item.value}</div>
        </div>
      ))}
    </div>
  );
}

export type GenerativeWidgetSpec =
  | { widgetType: "metrics"; title: string; items: MetricItem[] }
  | { widgetType: "bar_chart"; title: string; items: BarChartItem[] }
  | { widgetType: "table"; title: string; columns: string[]; rows: string[][] }
  | { widgetType: "checklist"; title: string; steps: PlanStepItem[]; files?: string[] }
  | { widgetType: "kv_grid"; title: string; items: KvItem[] }
  | { widgetType: "html"; title: string; html: string };

export function GenerativeWidgetBody({ spec }: { spec: GenerativeWidgetSpec }) {
  switch (spec.widgetType) {
    case "metrics":
      return <MetricsWidget items={spec.items} />;
    case "bar_chart":
      return <BarChartWidget items={spec.items} />;
    case "table":
      return <DataTableWidget columns={spec.columns} rows={spec.rows} />;
    case "checklist":
      return <PlanWidget steps={spec.steps} files={spec.files} />;
    case "kv_grid":
      return <ConfirmationWidget items={spec.items} />;
    case "html":
      return <InteractiveHtmlSandbox title={spec.title} html={spec.html} />;
  }
}
