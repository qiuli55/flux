# PR #71 P2 修复说明

起点：`17bfa2054932c9ffeeac4922327063c4438bc807`（本地分支 `fix/pr71-p2-review`）。
未提交、未推送、未升版本（仍 0.9.20 / 文档 0.1.0 契约版本），未改 `docs/openapi.json`。

## 改动文件

- `apps/desktop/src/desktopControl.ts`
- `apps/desktop/src/main.ts`
- `apps/desktop/test/desktop-control.test.mjs`
- `apps/web-dashboard/src/desktop/types.ts`
- `apps/web-dashboard/src/desktop/DesktopShareDialog.tsx`
- `apps/web-dashboard/src/desktop/DesktopShareDialog.test.tsx`（新增）
- `apps/web-dashboard/src/components/side/BuiltinBrowser.tsx`
- `backend/flux/desktop_input.py`
- `backend/flux/core/desktop_host/service.py`
- `backend/tests/test_desktop_input.py`（新增）
- `backend/tests/test_desktop_host.py`

## P2-1 OpenAPI

未改 API 模型，未手改 `docs/openapi.json`。`CommandResult` / `HostHeartbeat` / `ShareRequest`
的导出留给后续脚本，路径集合不变。

## P2-2 macOS 分享窗口（按产品选 B）

- `windowShareSupport()`：`darwin` / `macos` 返回 `supported: false`，reason 为
  「macOS 暂未提供可靠的窗口定位。当前环境无法单独分享窗口，请改为分享屏幕或区域。」；
  `win32` 保持支持；Linux 仍按 DISPLAY / Wayland 判断。
- 更新了该函数的注释，不再声称 macOS 可用。
- `requestShare()` 的初始 `desktop:share-requested` 载荷增加 `window_supported` 与 `note`；
  `DesktopShareRequest` 同步扩展。
- `DesktopShareDialog` 在系统选择器 / 自定义列表出现之前，就根据请求把按钮改成
  「选择屏幕或区域」、正文改成只提屏幕 / 区域，并展示中文 note。
- `configureDisplayMedia()`：`windowSharingAvailable()` 为 false 时 `useSystemPicker: false`，
  走 `chooseShareSource` + `filterShareSources`，只列屏幕源并带 note；Windows 仍用系统选择器。
- 仍收到 `kind=window` 时保留 `WINDOW_SHARE_UNSUPPORTED_FAILURE` 拒绝，绝不改成整桌面。
- `desktop_input.py` 未实现 macOS 窗口定位；窗口 kind 在 darwin 上继续中文失败。

## P2-3 type / key / scroll 限制在分享范围内

- `backend/flux/desktop_input.py` 新增可单测的 `prepare_input()`，在注入前统一校验：
  - 无效 / 缺失分享范围中文失败；
  - `kind=window`：linux/win32 定位并激活窗口，再重新定位确认；darwin 等无窗口定位的平台
    直接中文失败；
  - `kind=screen/region`：锚点有 x/y 就夹紧，否则取范围中心；滚轮先移动指针再滚，
    移动失败不滚动；键盘输入先激活该点所在窗口，并确认前台窗口矩形在分享范围内，
    无法确认就不输入；
  - 点击路径保持「先夹紧坐标再换算」，窗口点击只定位、不做额外激活。
- 所有失败信息均为中文，明确「未执行」及无法限制在范围内的原因。
- `DesktopHostService.session_input()`：scroll 始终携带夹紧后的范围内锚点（默认中心）；
  type / key 也携带范围内锚点，不改变对外工具成功语义。

## P2-4 离开 Solo 立即弹出 Agent 浏览器窗口

- `planAgentBrowserPlacement()` 增加 `hasWindow`：bounds 为空（null / 宽高为 0）时，
  已在独立窗口则保持窗口，否则立即 pop-out；不能创建窗口则 reject，文案为
  `AGENT_BROWSER_NO_SURFACE_MESSAGE`，绝不返回「先隐藏、等下次命令」。
- 新增纯函数 `browserCommandFailure()`：弹出失败标记只拦截除 `browser.close` 外的命令。
- `main.ts` 的 `desktop:agent-browser-bounds` 处理器按规划立即执行
  `placeAgentViewInSidebar` / `placeAgentViewInWindow`，不再只 `setVisible(false)`；
  已挂独立窗口的会话保持可见。
- 弹出失败时写入失败标记并 `destroyAgentView`；后续 `browser.*` 直接失败，
  `browser.close` 清理标记并销毁。
- `AgentBrowserPanel` 卸载时仍上报 bounds=null，并加注释说明主进程必须立刻弹窗。

## 跑过的测试

后端（`flock /workspace/.pytest.lock /workspace/flux/.venv/bin/python -m pytest ...`）：

```text
backend/tests/test_desktop_input.py backend/tests/test_desktop_host.py
19 passed
```

- `backend/flux/desktop_input.py`、`backend/flux/core/desktop_host/service.py`、
  `backend/tests/test_desktop_input.py`、`backend/tests/test_desktop_host.py` 均通过
  `ruff format` 与 `ruff check`。

前端：

```text
apps/desktop: tsc -p tsconfig.json 通过
node --test test/desktop-control.test.mjs -> 10 passed
apps/web-dashboard: tsc -b 通过
vitest run src/desktop/DesktopShareDialog.test.tsx -> 2 passed
```

测试时临时把 `/workspace/flux` 已安装的 `node_modules` 软链到本工作树，结束后已删除；
未修改其它工作树，也未跑全量 pytest / deploy。
