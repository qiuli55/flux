# PR #71 安全审查 P2 修复说明

起点：`315af4f8e730a019afc577384f34410230ee713f`（本地分支 `fix/pr71-p2-sec`）
本次只处理两条安全审查 P2；未改 API 形状、未升版本、未跑全量 pytest、未提交。

## 改动文件

### 桌面 / Agent 浏览器导航拦截（P2-1）

- `apps/desktop/src/browser.ts`
  - 新增 `attachBrowserNavigationGuard(webContents, getBlockedOrigins, options)`。
  - 同一处理函数同时挂到 `will-navigate`、`will-redirect`，以及仅主框架生效的
    `will-frame-navigate`（避免误伤页面自建的 `about:blank` 子框架）。
  - 判断规则与 `resolveHttpUrl` / `originBlocked` 完全一致：只允许 http/https，
    拒绝危险协议，拒绝工作台 / 本机后端 origin，并继续按端口把 `localhost` /
    `127.0.0.1` 视为同一服务。
  - 命中时 `preventDefault()` 并回调中文原因；用户视图与 Agent 视图分别复用既有文案，
    规则保持同一套。返回卸载函数。
- `apps/desktop/src/main.ts`
  - `makeBrowserView(partition, label)` 改用统一守卫；用户内置浏览器（`ensureUserBrowser`）
    与 Agent 浏览器（`agentView`）都走同一条路径。
  - 保留 `runBrowserCommand` / `desktop:user-browser-navigate` 在 `loadURL` 前的原有校验。
  - `loadUrl()` 增加本次加载的拦截回调：守卫一旦取消导航，立即以中文原因 reject
    （说明不能打开工作台/后端自身、导航已取消、操作未完成），并 `webContents.stop()`；
    不再等 20 秒超时，也不会把取消导航显示成 `页面加载失败（-3 …）`。
    `did-fail-load` 因本次取消而触发时由 `settled` 归并，不覆盖中文原因。
  - 未改主窗口（工作台自身）的 `will-navigate`。
- `apps/desktop/test/browser.test.mjs`
  - 用 `EventEmitter` 模拟 webContents，覆盖：
    `will-navigate` / `will-redirect` / `will-frame-navigate` 均拦截 blocked origin；
    单独验证 redirect（不只 navigate）；普通 http/https 不拦截；
    `localhost` 与 `127.0.0.1` 同端口别名同样拦截；危险协议拦截；
    用户视图中文文案；`will-frame-navigate` 子框架 `about:blank` 不误拦。

### Web 工作台关闭页内 iframe（P2-2）

- `apps/web-dashboard/src/components/side/BuiltinBrowser.tsx`
  - 删除 Web 分支的 `<iframe>` 渲染与 `webUrl` 状态；Web 上不再嵌入任何页面。
  - Web 上提交地址（包括合法 https）会中文失败，文案含「需要电脑」，说明内置浏览器
    只在本机 Electron 桌面端运行、当前工作台页面不能打开网页。
  - 危险协议仍在地址解析阶段按原中文文案拒绝。
  - Web 说明文案改为诚实的「需要电脑」；桌面端 `WebContentsView` 路径保持不变。
  - `AgentBrowserPanel` 缺少桌面桥时继续只显示「需要电脑」，不渲染 iframe、
    不假装会话已打开；文案补充「Web 工作台不会内嵌网页」。
- `apps/web-dashboard/src/components/side/SoloSidePanel.tsx`
  - 首页常用站点副标题从「Web 嵌入」改为「需要电脑」。
- `apps/web-dashboard/src/styles/design-v2.css`
  - 更新过时注释（不再声称 Web 端是受控 iframe）。
- `apps/web-dashboard/src/components/side/BuiltinBrowser.test.tsx`
  - 删除「Web 端受控 iframe」用例；改为 Web 打开 `https://example.com` 得到含
    「需要电脑」的中文失败且无 iframe。
  - 保留危险协议中文拒绝且无 iframe；保留桌面端交给主进程且无 iframe。
  - 新增 `AgentBrowserPanel` Web 场景：显示「需要电脑」、无 iframe。
- `apps/web-dashboard/src/components/side/SoloSidePanel.test.tsx`
  - 期望从「Web 端用受控 iframe 浏览」改为「打开浏览器需要电脑」，并断言页面无 iframe。

## 测试与结果

工作树本身没有 `node_modules`；测试时临时把 `/workspace/flux/apps/*/node_modules`
软链到本工作树，测试后已删除软链。未修改其它工作树文件。

```text
cd apps/desktop && npx tsc -p tsconfig.json          # 通过
cd apps/desktop && node --test test/browser.test.mjs # 12 passed, 0 failed
cd apps/web-dashboard && npx tsc -b --pretty false   # 通过
cd apps/web-dashboard && npx vitest run \
  src/components/side/BuiltinBrowser.test.tsx \
  src/components/side/SoloSidePanel.test.tsx         # 2 files / 6 tests passed
```

未改 Python，因此没有 ruff / pytest 变更；未跑全量 pytest，未部署，未升版本。
