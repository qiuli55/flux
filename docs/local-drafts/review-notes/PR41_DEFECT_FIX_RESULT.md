# PR #41 缺陷修复结果（fix/pr41-defect-review）

基线：`52548f69fc12091ab46c09f959f801cf073f18f4`（PR #41 head，远程 `fix/security-review-p0-p1`）。
本次只修两条功能正确性 P1 与可改建议项，未重做 #41 已有安全修复，未 commit / push / 开 PR / 升版本。

## P1-1：同机直连「退出登录」不再解绑主人

**后端**（`backend/flux/api/v1/cloud.py`）
- `POST /api/v1/cloud/logout` 行为改为**只清当前客户端的 `flux_auth_token` /
  `flux_refresh_token` cookie**；不再因为 `is_local_owner_request` 为真而
  `clear_session` + `clear_owner`。
- 新增 `POST /api/v1/cloud/unbind`：专用解绑端点，仍由本机主人鉴权保护
  （回环直连且无转发头，或有效 `FLUX_AUTH_TOKEN`），执行 `clear_session` +
  `clear_owner` 并清 cookie。未鉴权公网请求返回 401。
- OpenAPI 里 logout 的 summary 同步更新，新增 `/api/v1/cloud/unbind` 条目。

**前端**
- `apps/web-dashboard/src/api/auth.ts`：新增 `unbindLocalOwner()`；`logoutCloudSession()`
  仍只调用 `/cloud/logout`，并在注释与行为上明确「只清当前客户端」。
- `apps/web-dashboard/src/pages/SettingsPage.tsx`：
  - 「退出登录」文案改为只清当前浏览器 cookie、不解绑本机、不影响其它设备；
  - 新增「解除本机绑定」入口，文案说明会影响其它设备与后台同步，点击后走现有
    `Modal` 二次确认，确认后调用 `unbindLocalOwner()`，失败用 toast 展示后端消息。

**测试**
- `test_loopback_logout_only_clears_client_cookie`：回环普通 logout 后服务器会话与
  主人文件**仍然存在**，只清 cookie。
- `test_loopback_unbind_clears_server_session_and_owner`：专用端点才清除两者。
- `test_public_unbind_cannot_clear_server_session`：公网未鉴权调用 401 且文件原样。
- `test_public_unbind_with_local_token_succeeds`：带有效 `FLUX_AUTH_TOKEN` 可解绑。

## P1-2：不属于本实例的登录返回明确错误 + 升级迁移 + 文档

**exchange / refresh**（`backend/flux/api/v1/cloud.py`）
- 换票 / 续期后：
  - 本机主人请求：维持原逻辑写服务器单例并绑定主人，种 cookie 返回 200；
  - 否则仅当 `is_cloud_user_allowed(settings, session.user_id)` 为真才种 cookie 并 200；
  - 否则抛 `PermissionDeniedError`（403 / `permission_denied`），**不种登录 cookie、
    不写服务器单例**，中文消息区分「有允许名单但账号不在其中」与「尚未绑定主人」，
    并提示本机绑定或配置 `FLUX_CLOUD_ALLOWED_USERS`。

**前端**
- `apps/web-dashboard/src/api/auth.ts`：`AuthBootstrap` 增加 `"error"`；
  exchange 失败时保存 `bootstrapError` 并返回 `"error"`，不再 `window.location.replace`
  回登录页；一次性 code 仍会从地址栏移除。兑换成功但 `/cloud/session` 仍未认证时也
  落到 `error`，避免循环。
- `apps/web-dashboard/src/app/AuthGate.tsx`：`error` 时留在原地展示后端中文错误，
  提供「重新登录」按钮由用户主动跳账号云登录页。

**升级迁移**（`backend/flux/main.py`）
- 新增 `_migrate_legacy_owner()`：在启动闸门与日志初始化之后、未绑定 warning 之前执行。
  若 `load_owner` 为空且 `load_session` 的 `user_id` 非空，则把该用户 `save_owner`
  （保留 username），并记 info 日志。已有主人时不覆盖。
- 未绑定 warning 文案补充：公网官方 Web 无法自行完成首次绑定，需本机回环 /
  `FLUX_AUTH_TOKEN` 登录一次或配置允许名单。

**部署文档**（`deploy/flux-server.env.example`）
- 删除「唯一必填项是 FLUX_AUTH_TOKEN」的旧说法。
- 说明公网账号云登录还需 `FLUX_CLOUD_ALLOWED_USERS`，或先在本机完成一次主人绑定；
  明确公网官方 Web 不能自行首次绑定；说明升级会从已有 `cloud.json` 迁移绑定。
- 补充 `FLUX_CLOUD_SECRET_KEY` / `FLUX_CLOUD_ALLOWED_USERS` / `FLUX_CLOUD_BASE_URL` /
  `FLUX_CLOUD_RETURN_URL` / `FLUX_CLOUD_OWNER_FILE` / `FLUX_CLOUD_SESSION_FILE` 示例
  （不含真实密钥）。

## 建议项

1. **允许名单用户 username 为空**：已改。`_client_user` 现在按「本机主人文件（仅当
   sub 等于主人）→ `CloudSession.username` → JWT `username`/`name`/`preferred_username`」
   回填展示名；不会把服务器单例主人身份给其它 sub。refresh 响应与 `/session` 均有覆盖测试。
2. **`Settings.auth_token` 注释**：已改为与启动闸门一致：仅 env 非 server 且监听回环
   才允许空令牌，server / 非回环必须配置。
3. **MCP 查询参数令牌默认关闭**：已在 `deploy/flux-server.env.example` 补充说明：
   默认只认 `Authorization` 头；只能填 URL 的连接器需显式设置
   `FLUX_MCP_ALLOW_QUERY_TOKEN=true`，并接受查询参数进入访问日志的风险。

## 测试

最终结果：

```
cd /workspace/flux-fix-pr41-defects/backend
flock /workspace/.pytest.lock /workspace/flux-security-review-fixes/.venv/bin/python -m pytest \
  tests/test_cloud_auth_binding.py tests/test_rest_auth.py
# 57 passed, 7 warnings

flock /workspace/.pytest.lock /workspace/flux-security-review-fixes/.venv/bin/python -m pytest \
  tests/test_openapi_contract.py tests/test_mcp_server.py
# 61 passed, 1 warning
```

另外对改动过的 Python 文件执行了：

```
ruff format flux/api/v1/cloud.py flux/main.py flux/config.py tests/test_cloud_auth_binding.py
ruff check  flux/api/v1/cloud.py flux/main.py flux/config.py tests/test_cloud_auth_binding.py
# All checks passed!
```

`docs/openapi.json` 采用手工增补：HEAD 上该文件已存在与本任务无关的契约漂移
（例如 claude-account 端点），因此没有整包运行 `scripts/export_openapi.py`，
只加入 `/api/v1/cloud/unbind` 并更新 logout summary，已用运行时生成的 schema 逐字比对。

## 未测项

- 前端未跑 `tsc` / `vite build`：本 worktree 的 `apps/web-dashboard` 没有
  `node_modules`，无法执行类型检查与构建；改动已按现有类型与组件用法人工核对。
