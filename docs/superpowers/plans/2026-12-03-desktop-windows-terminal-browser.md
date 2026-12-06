# 桌面端继续完善：Windows 终端与内置浏览器

> 承接 `2026-11-30-interface-redesign.md` / `2026-12-01-desktop-startup-auth.md`。
> 本轮只补齐「共享工作台在 Windows 上的真实缺口」，不新增业务能力、不改权限模型。

**Goal:** 让 Windows 桌面端的终端真正可用（ConPTY），并把任务侧栏里只占位的「内置浏览器」换成桌面端真实浏览器。

**验证基线:** `npm --prefix apps/web-dashboard test`、`npm --prefix apps/desktop test`、
后端 `pytest`（Windows 上以完整账户名作为 `USERNAME` 运行 ACL 相关用例）。

## Task 1: Windows Human Terminal（ConPTY）

- [x] `backend/flux/core/terminal/conpty.py`：ConPTY 原语。shell 以 `CREATE_SUSPENDED` 创建、
      放入 `KILL_ON_JOB_CLOSE` 的 Job 后恢复；专用线程阻塞读输出、看护线程在 shell 退出后关
      伪控制台；输入写入串行化，释放后拒绝写已关闭句柄。
- [x] `windows_pty.py`：复用 `HumanPtyService` 的会话/事件/回放/终结，仅替换平台部分；
      停止确认 = Job 内无存活进程（每轮重发终止），先关控制台再强杀。
- [x] `pty_service.create_human_pty_service()` 按平台选择实现；容器改用它。POSIX 逻辑未改语义。
- [x] 先落库 stopped、再通知订阅者流结束：客户端一收到 closed 刷新，看到的必须已是 stopped。
- [x] 测试：`backend/tests/test_human_pty_windows.py`（13 项，含中文、resize、进程树、
      shell 自退出、WebSocket、孤儿回收、环境清理、shell 选择）。
- [x] `interface-smoke.mjs` 增加真实窗口的 Human Terminal 段（Electron WS 代理 → FastAPI → ConPTY）。
- [x] 文档：`doc/HUMAN_TERMINAL_PTY.md`、`docs/interface-coverage.md`、桌面 README。
- [x] `docs/openapi.json` 重新导出（同时补上了登录接口合并后遗漏的 `/cloud/login` 契约）。

## Task 2: 内置浏览器（Electron）

方案（与既有桌面壳一致，不引入 `<webview>` 这类被 Electron 标记为不稳定的组件）：

- 独立浏览器窗口：统一的 40px 顶栏 + 标签页 + 地址栏，页面内容用 `WebContentsView` 承载。
- 独立 session（`persist:flux-browser`）：不携带工作台 cookie；preload 只在窗口壳上，
  远程页面永远拿不到桥接。
- 网络策略：只放行 http(s)；拦截指向 Flux 后端/工作台端口的请求（防止远程页面借浏览器
  打本机 API），同时允许 `localhost` / 开发端口用于预览工作区页面。
- 代理：跟随系统 / 直连 / 自定义（http、socks5），沿用落盘偏好，浏览器菜单与设置页同源。
- 隐私：清浏览数据、历史记录（本地、可清空）；权限请求默认拒绝（剪贴板写除外）。
- 未接入时的占位文案与「后续接入」徽标必须删除，不得留下假入口。

- [ ] 主进程：BrowserWindow + 标签模型 + `WebContentsView` 布局同步 + 快捷键 + 右键菜单。
- [ ] 壳页面：React 路由 `?fluxWindow=browser` 渲染标签条/地址栏/新标签页/错误页。
- [ ] Web 与无桌面桥接的环境：入口回退为系统浏览器打开，不显示假浏览器。
- [ ] 测试：主进程单元/集成 + 真实窗口 smoke（导航、标签、代理摘要、拦截本机端口）。

## 已知不做

- 不在本轮引入自动更新、签名发布或 Linux 实机验收。
- 不迁移 Avalonia 的设计画布与账户页；它们是后续独立任务。
