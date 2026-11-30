/**
 * Monaco 的一次性装配：Worker、主题、语言映射、缺省语法。
 *
 * 三件事都只做一次，由模块加载时的副作用完成（Vite 保证单例）：
 * 1. `MonacoEnvironment.getWorker` —— 按 label 返回对应 worker，Vite 用 `?worker` 打成独立 chunk；
 * 2. `flux-dark` 主题 —— 取色全部来自 styles/tokens.css，和 Web 端其它面板同一套色板；
 * 3. 语言映射 —— 后端 registry 的 languageId 与 Monaco 内置 id 并不完全同名（shellscript / proto …），
 *    后端有而 Monaco 没有的（zig / nix / cmake …）用一份通用 Monarch 兜底，保证至少有注释/字符串/关键字着色。
 */
import * as monaco from "monaco-editor";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import CssWorker from "monaco-editor/esm/vs/language/css/css.worker?worker";
import HtmlWorker from "monaco-editor/esm/vs/language/html/html.worker?worker";
import JsonWorker from "monaco-editor/esm/vs/language/json/json.worker?worker";
import TsWorker from "monaco-editor/esm/vs/language/typescript/ts.worker?worker";

import type { IdeCatalog } from "../../api/types";

declare global {
  interface Window {
    MonacoEnvironment?: monaco.Environment;
  }
}

window.MonacoEnvironment = {
  getWorker(_workerId: string, label: string) {
    switch (label) {
      case "json":
        return new JsonWorker();
      case "css":
      case "scss":
      case "less":
        return new CssWorker();
      case "html":
      case "handlebars":
      case "razor":
        return new HtmlWorker();
      case "typescript":
      case "javascript":
        return new TsWorker();
      default:
        return new EditorWorker();
    }
  },
};

export const FLUX_THEME = "flux-workspace";

/** Read the same semantic palette as dialogs and workspaces, including live theme changes. */
function applyEditorTheme() {
  const style = getComputedStyle(document.documentElement);
  const color = (name: string) => style.getPropertyValue(`--tn-${name}`).trim()
    .replace(/^#([a-f\d])([a-f\d])([a-f\d])$/i, "#$1$1$2$2$3$3");
  const rule = (token: string, name: string, fontStyle?: string) => ({ token, foreground: color(name).replace("#", ""), fontStyle });
  monaco.editor.defineTheme(FLUX_THEME, {
    base: document.documentElement.dataset.theme === "dark" ? "vs-dark" : "vs",
    inherit: true,
    rules: [rule("", "text"), rule("comment", "text-3", "italic"), rule("keyword", "accent"),
      rule("string", "success"), rule("number", "warn"), rule("type", "info"), rule("type.identifier", "info"),
      rule("function", "accent"), rule("delimiter", "text-2"), rule("tag", "accent"), rule("attribute.name", "info"), rule("invalid", "danger")],
    colors: {
      "editor.background": color("panel"), "editor.foreground": color("text"),
      "editorCursor.foreground": color("accent"), "editor.lineHighlightBackground": color("panel-2"),
      "editor.selectionBackground": color("accent-soft"), "editor.inactiveSelectionBackground": color("panel-3"),
      "editor.findMatchBackground": color("warn-soft"), "editor.findMatchHighlightBackground": color("warn-soft"),
      "editorLineNumber.foreground": color("text-4"), "editorLineNumber.activeForeground": color("text"),
      "editorIndentGuide.background1": color("line-soft"), "editorIndentGuide.activeBackground1": color("line-strong"),
      "editorWhitespace.foreground": color("line-strong"), "editorGutter.background": color("panel"),
      "editorGutter.addedBackground": color("success"), "editorGutter.modifiedBackground": color("info"), "editorGutter.deletedBackground": color("danger"),
      "editorWidget.background": color("panel"), "editorWidget.border": color("line"), "editorWidget.foreground": color("text"),
      "editorSuggestWidget.background": color("panel"), "editorSuggestWidget.border": color("line"),
      "editorSuggestWidget.selectedBackground": color("accent-soft"), "editorSuggestWidget.highlightForeground": color("accent"),
      "editorHoverWidget.background": color("panel"), "editorHoverWidget.border": color("line"), "editorHoverWidget.foreground": color("text"),
      "editorError.foreground": color("danger"), "editorWarning.foreground": color("warn"), "editorInfo.foreground": color("info"),
      "editorInlayHint.background": color("panel-2"), "editorInlayHint.foreground": color("text-3"),
      "editorLink.activeForeground": color("accent"), "editorCodeLens.foreground": color("text-3"),
      "minimap.background": color("panel"), "scrollbarSlider.background": color("line"),
      "scrollbarSlider.hoverBackground": color("line-strong"), "scrollbarSlider.activeBackground": color("accent-line"),
      "editorStickyScroll.background": color("panel"), "editorStickyScrollHover.background": color("panel-2"),
      "focusBorder": color("accent-line"), "menu.background": color("panel"), "menu.foreground": color("text"),
      "menu.selectionBackground": color("accent-soft"), "input.background": color("panel"), "input.border": color("line"),
      "input.foreground": color("text"), "list.hoverBackground": color("panel-2"),
      "list.activeSelectionBackground": color("accent-soft"), "list.inactiveSelectionBackground": color("panel-2"),
      "diffEditor.insertedTextBackground": color("success-soft"), "diffEditor.removedTextBackground": color("danger-soft"),
    },
  });
  monaco.editor.setTheme(FLUX_THEME);
}
applyEditorTheme();
const themeObserver = new MutationObserver(applyEditorTheme);
themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
if (import.meta.hot) import.meta.hot.dispose(() => themeObserver.disconnect());

/** 后端 languageId → Monaco 内置 languageId（不同名的那些） */
const LANGUAGE_ALIASES: Record<string, string> = {
  typescriptreact: "typescript",
  javascriptreact: "javascript",
  shellscript: "shell",
  proto: "protobuf",
  "objective-cpp": "objective-c",
  c: "cpp",
  sass: "scss",
  terraform: "hcl",
  mdx: "markdown",
  vue: "html",
  svelte: "html",
  bibtex: "latex",
};

interface FallbackSpec {
  keywords: string[];
  /** 行注释前缀（不传就没有行注释） */
  line?: string;
  /** 块注释开闭 */
  block?: [string, string];
}

/** Monaco 0.52 没有内置语法的语言：用通用 Monarch 兜底 */
const FALLBACK_LANGUAGES: Record<string, FallbackSpec> = {
  zig: {
    keywords: "const var fn pub export extern struct enum union error return if else while for switch catch try defer async await comptime inline noinline usingnamespace test break continue orelse and or".split(" "),
    line: "//",
  },
  prisma: {
    keywords: "model enum datasource generator type view provider url relation fields map id default updatedAt unique index".split(" "),
    line: "//",
  },
  haskell: {
    keywords: "module where import qualified hiding as data type newtype class instance deriving do case of let in if then else infixl infixr foreign".split(" "),
    line: "--",
    block: ["{-", "-}"],
  },
  erlang: {
    keywords: "module export import spec type record case of end fun when receive after try catch if begin".split(" "),
    line: "%",
  },
  typst: {
    keywords: "let set show import include if else for while in not and or none auto context return".split(" "),
    line: "//",
    block: ["/*", "*/"],
  },
  nix: {
    keywords: "let in with rec inherit if then else assert import builtins true false null".split(" "),
    line: "#",
    block: ["/*", "*/"],
  },
  cmake: {
    keywords: "cmake_minimum_required project set unset if elseif else endif foreach endforeach function endfunction macro endmacro include add_executable add_library add_subdirectory target_link_libraries target_include_directories target_compile_options target_compile_definitions install find_package message return option list string file".split(" "),
    line: "#",
  },
  makefile: {
    keywords: "include ifeq ifneq ifdef ifndef else endif define endef export unexport override vpath".split(" "),
    line: "#",
  },
  latex: {
    keywords: "documentclass usepackage begin end section subsection subsubsection paragraph chapter part textbf textit emph cite label ref eqref includegraphics item newcommand renewcommand input".split(" "),
    line: "%",
  },
  groovy: {
    keywords: "def class interface enum trait if else for while switch case break continue return try catch finally throw import package new static final void public private protected extends implements".split(" "),
    line: "//",
    block: ["/*", "*/"],
  },
};

function escapeForRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function buildFallbackMonarch(spec: FallbackSpec): monaco.languages.IMonarchLanguage {
  const root: monaco.languages.IMonarchLanguageRule[] = [
    [/[a-zA-Z_$][\w$]*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
    { include: "@whitespace" },
    [/[{}()[\]]/, "@brackets"],
    [/[<>](?!@symbols)/, "@brackets"],
    [/@symbols/, { cases: { "@operators": "operator", "@default": "delimiter" } }],
    [/\d*\.\d+([eE][-+]?\d+)?/, "number.float"],
    [/0[xX][0-9a-fA-F]+/, "number.hex"],
    [/\d+/, "number"],
    [/[;,.]/, "delimiter"],
    [/"/, { token: "string.quote", bracket: "@open", next: "@stringDouble" }],
    [/'/, { token: "string.quote", bracket: "@open", next: "@stringSingle" }],
  ];
  const whitespace: monaco.languages.IMonarchLanguageRule[] = [[/[ \t\r\n]+/, "white"]];
  if (spec.line) whitespace.push([new RegExp(`${escapeForRegExp(spec.line)}.*$`), "comment"]);
  const tokenizer: Record<string, monaco.languages.IMonarchLanguageRule[]> = {
    root,
    whitespace,
    stringDouble: [
      [/[^"\\]+/, "string"],
      [/\\./, "string.escape"],
      [/"/, { token: "string.quote", bracket: "@close", next: "@pop" }],
    ],
    stringSingle: [
      [/[^'\\]+/, "string"],
      [/\\./, "string.escape"],
      [/'/, { token: "string.quote", bracket: "@close", next: "@pop" }],
    ],
  };
  if (spec.block) {
    const [open, close] = spec.block;
    root.splice(2, 0, [
      new RegExp(escapeForRegExp(open)),
      { token: "comment", next: "@blockComment" },
    ]);
    tokenizer.blockComment = [
      [new RegExp(escapeForRegExp(close)), { token: "comment", next: "@pop" }],
      [/./, "comment"],
    ];
  }
  return {
    defaultToken: "",
    tokenPostfix: "",
    keywords: spec.keywords,
    operators: ["=", ">", "<", "!", "~", "?", ":", "==", "<=", ">=", "!=", "&&", "||", "++", "--", "+", "-", "*", "/", "&", "|", "^", "%", "->", "=>", "::"],
    symbols: /[=><!~?:&|+\-*/^%]+/,
    tokenizer,
  };
}

const registered = new Set<string>();

/** 后端 languageId → 可直接喂给 Monaco 的 languageId */
export function monacoLanguageFor(languageId: string | null | undefined): string {
  if (!languageId) return "plaintext";
  const alias = LANGUAGE_ALIASES[languageId] ?? languageId;
  const known = monaco.languages.getLanguages().some((item) => item.id === alias);
  if (known) return alias;
  const fallback = FALLBACK_LANGUAGES[languageId];
  if (!fallback) return "plaintext";
  if (!registered.has(languageId)) {
    registered.add(languageId);
    monaco.languages.register({ id: languageId, extensions: [], aliases: [languageId] });
    monaco.languages.setMonarchTokensProvider(languageId, buildFallbackMonarch(fallback));
    monaco.languages.setLanguageConfiguration(languageId, {
      comments: fallback.line
        ? fallback.block
          ? { lineComment: fallback.line, blockComment: fallback.block }
          : { lineComment: fallback.line }
        : fallback.block
          ? { blockComment: fallback.block }
          : undefined,
      brackets: [
        ["{", "}"],
        ["[", "]"],
        ["(", ")"],
      ],
      autoClosingPairs: [
        { open: "{", close: "}" },
        { open: "[", close: "]" },
        { open: "(", close: ")" },
        { open: '"', close: '"' },
        { open: "'", close: "'" },
      ],
    });
  }
  return languageId;
}

/**
 * 按路径推断后端 languageId。
 *
 * 与后端 `registry.language_for_path` 同口径：先查精确文件名（Dockerfile / CMakeLists.txt），
 * 再取最后一个 `.` 之后的后缀。
 */
export function languageIdForPath(catalog: IdeCatalog | null, path: string): string | null {
  if (!catalog) return null;
  const name = path.split("/").pop()?.toLowerCase() ?? "";
  if (!name) return null;
  const byName = catalog.filenames[name];
  if (byName) return byName;
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return null;
  return catalog.extensions[name.slice(dot)] ?? null;
}

/** 该语言用哪个语言服务器；没有服务器返回 null */
export function serverForLanguage(catalog: IdeCatalog | null, languageId: string | null): string | null {
  if (!catalog || !languageId) return null;
  return catalog.languages.find((item) => item.id === languageId)?.server ?? null;
}

export { monaco };
