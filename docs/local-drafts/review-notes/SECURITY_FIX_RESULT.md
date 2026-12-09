# 安全审查 P0/P1 修复结果

- 工作树：`/workspace/flux-security-review-fixes`
- 分支：`fix/security-review-p0-p1`（基于 `origin/main`，HEAD 仍为 `f91e066`）
- 未提交；未 commit / push / PR / 升版本 / 部署。

## 一、沿用的已有未提交改动

在 @flux 留下的改动上补完，没有重写或丢弃：

- `backend/flux/api/auth.py`：云令牌必须属于本实例；本机主人鉴权；启动配置闸门；CSRF 同源校验。
- `backend/flux/api/ws_auth.py`：WS 与 REST 共用云令牌判断，并认 `flux_auth_token` cookie。
- `backend/flux/api/v1/cloud.py`：客户端 cookie 与服务器单例会话分离（P0-2）。
- `backend/flux/cloud/session.py`：`verify_hs256` 强制 `exp`，可选的 `iss` / `aud`。
- `backend/flux/config.py`：`auth_required` / `listen_host`、云用户允许名单、`cloud_owner_file`、MCP 查询参数开关。
- `backend/flux/main.py`：启动闸门、`env=server` 关闭 `/docs` 与 `/openapi.json`。
- `backend/flux/api/internal_tap.py`：`/internal/llm-tap` 只认同机直连。
- `backend/flux/core/mcp/server.py`：查询参数令牌默认关闭（P2-4）。
- `backend/flux/core/attachment_store.py`、`api/v1/uploads.py`、`api/v1/tasks.py`、`core/agent_runtime/runtimes/service.py`：上传/消息不再下发绝对路径，Agent 侧按 id 还原（P2-8）。
- 新增 `backend/flux/cloud/owner.py`：本机绑定主人的 0600 落盘与读取。

## 二、本次补充的内容

### 1. Web 前端改为 HttpOnly cookie（P1-2）

- `apps/web-dashboard/src/api/auth.ts` 重写：
  - 不再把 access / refresh token 写 localStorage，也不再由页面脚本写 cookie；
  - 所有云端请求统一 `credentials: "include"`；
  - 启动引导以 `GET /cloud/session`（带 cookie）为准，兑换登录码后再次确认 session；
  - 续期 `POST /cloud/refresh` 不再从 JS 传 refresh token，完全依赖 HttpOnly refresh cookie；
  - 新增 `logoutCloudSession()` 调用 `POST /cloud/logout`；
  - 内存里只保留 `id` / `username` 展示信息。
- `apps/web-dashboard/src/api/client.ts`：业务请求统一 `credentials: "include"`，401 时用 refresh cookie 续期一次；移除 `Authorization` 注入；更新过时注释。
- `apps/web-dashboard/src/api/base.ts`：更新过时注释。
- `apps/web-dashboard/src/components/workspace/WorkspacePicker.tsx`：补 `credentials: "include"`。
- `apps/web-dashboard/src/pages/SettingsPage.tsx`：接入「退出登录」按钮（调用 `logoutCloudSession()`），并更新认证方式说明。
- 兼容性：桌面端同机直连仍靠后端回环放行；手机 / 桌面仍可使用 JSON 里的 Bearer 令牌（Web 不持久化）。

### 2. nginx 只暴露必要前缀（P1-3）

`deploy/nginx-flux-mobile.conf` 删除 `location /mobile/` 全量反代，改为：

- `location /mobile/api/v1` → `proxy_pass http://127.0.0.1:8801/api/v1`；
- `location /mobile/mcp` → `proxy_pass http://127.0.0.1:8801/mcp`。

保留 `X-Forwarded-For` / `X-Real-IP` / `X-Forwarded-Proto` / `Host`、SSE 不缓冲、WebSocket upgrade、3600s 超时、`client_max_body_size 60m`。`/internal`、`/docs`、`/openapi.json` 不再经 `/mobile/` 暴露。

### 3. 后端小补强

- `is_cloud_user_allowed` 改为真正的「允许名单 **或** 本机绑定主人」（与模块文档一致）。
- `GET /cloud/session` 也接受 `Authorization: Bearer` 的云令牌（手机 / 桌面兼容），仍只回报出示令牌的客户端身份，不读服务器单例主人。
- `authenticated_websocket`：Bearer 为空时回退到 `flux_auth_token` cookie，与 REST 的 `request_token` 保持一致。
- `cloud.py` 的四个端点改用 FastAPI 注入的 `Response` 设置 cookie，返回 dict，保留原响应 schema（避免 OpenAPI 契约退化）。
- `docs/openapi.json` 只更新了 cloud 相关条目（`CloudRefreshIn` 与 4 个 `/api/v1/cloud/*` 路径），未纳入 HEAD 上既有的无关漂移。

## 三、P0/P1 最终修法

### P0-1 云 token 不再等于本机主人

- `cloud_access_claims`：必须 HS256 验签通过、`typ=access`、`exp` 有效、`sub` 非空；配置了 `iss` / `aud` 时再校验。
- `is_cloud_user_allowed`：`sub` 在 `FLUX_CLOUD_ALLOWED_USERS`，或等于 `cloud_owner_file` 里本机绑定的主人。
- 绑定主人只发生在 `cloud.py` 的 exchange / refresh / session 中，且必须 `is_local_owner_request`（回环无转发头，或有效 `FLUX_AUTH_TOKEN`）。
- REST 与 WebSocket 共用同一判断。

### P0-2 客户端会话与服务器单例分离

- `/api/v1/cloud/*` 仍不挂 `require_rest_auth`（未登录要能换票）。
- exchange / refresh / logout 只有本机主人鉴权通过才 `save_session` / `clear_session` / `save_owner` / `clear_owner`。
- 未鉴权公网请求只拿到自己的 Set-Cookie，或只清除自己的 cookie。
- `GET /cloud/session` 只反映发起请求的客户端；不带对应用户令牌时不会泄露服务器单例里的主人身份。

### P1-1 启动期禁止空令牌 fail-open

- `validate_auth_configuration` 在 `create_app()` 中：`env=server` 或监听非回环且 `FLUX_AUTH_TOKEN` 为空 → 抛 `RuntimeError`。
- `Settings.auth_required` + REST / WS 请求期兜底，即使绕过启动闸门也不放行。
- `env=test` / `local` + 回环监听仍允许空令牌，保证本地开发与测试。

### P1-2 浏览器 cookie 方案

- 后端 exchange / refresh 用 `Set-Cookie` 下发 HttpOnly `flux_auth_token`（path `/`）与 `flux_refresh_token`（path `/api/v1/cloud`），`SameSite=lax`，`Secure` 按 `X-Forwarded-Proto` / scheme。
- 状态改变请求做 Origin / Referer 同源校验（带 `Authorization` 的非浏览器客户端跳过）。
- Web 前端已改为 cookie（见上）。

### P1-3 内部面收口

- `/internal/llm-tap/*` 先判 `is_trusted_local`，否则 404（路径 token 正确也一样）。
- `env=server` 关闭 `/docs`、`/openapi.json`。
- nginx `/mobile/` 只开放 `/api/v1` 与 `/mcp`。

保留的 P2：`verify_hs256` 缺 `exp` 拒绝（P2-2）、生产关 docs（P2-3）、MCP 查询参数默认关闭（P2-4）、上传不回绝对路径（P2-8）。

## 四、测试

环境：仓库根 `.venv`（Python 3.13 / pytest 9.1.1）。测试命令均在本 worktree 的 `backend/` 下执行。

### 主回归（任务指定）

```bash
../.venv/bin/python -m pytest tests/test_rest_auth.py tests/test_attachments.py \
  tests/test_mcp_server.py tests/test_llm_stream_tap.py tests/test_cloud_auth_binding.py
```

结果：**121 passed**（32.62s）。

### 新增安全用例（`backend/tests/test_cloud_auth_binding.py`）

- P0-1：允许名单通过 / 非名单 401；缺 exp、typ 错、过期、签名错、空 sub 均 401；绑定主人通过；iss/aud 配置后不匹配 401。
- P0-2：公网 exchange 不写 `cloud.json` / 不绑主人；回环 exchange 写并绑定；带 `X-Forwarded-For` 的回环不写；带有效 `FLUX_AUTH_TOKEN` 的公网请求可写；公网 logout 不清服务器会话 / 不解绑，只清自己的 cookie；回环 logout 清；`GET /session` 不泄露单例主人；Web 续期只靠 cookie 且公网不写单例。
- P1-2：WS 接受本实例云 token（Authorization 与 cookie 两种），拒绝非本实例 / 缺 exp 的云 token。
- P1-1 / docs：`env=server` 空令牌拒绝启动；非回环监听空令牌拒绝；`env=test` 仍可启动；请求期不 fail-open；`env=server` 下 `/docs`、`/openapi.json` 404。
- P1-3：公网 / 带转发头的 `/internal/llm-tap/<正确 token>` 均 404；同机直连进入原逻辑（上游不可达返回 502）。
- P2-4：MCP 查询参数令牌默认 401；显式打开 `mcp_allow_query_token` 后 200。

### 更广的受影响后端测试

```bash
../.venv/bin/python -m pytest tests/test_rest_auth.py tests/test_attachments.py \
  tests/test_mcp_server.py tests/test_llm_stream_tap.py tests/test_cloud_auth_binding.py \
  tests/test_openapi_contract.py tests/test_api.py tests/test_tasks_api.py \
  tests/test_task_messages_api.py tests/test_user_memory_cloud.py tests/test_mcp_connectors.py
```

结果：**214 passed**。

### 全量后端测试

```bash
../.venv/bin/python -m pytest -p no:warnings
```

结果：**exit 0，全部通过**（运行前 `--collect-only` 为 1698 项；运行期间输出按 `-q` 只显示进度点）。

说明：全量进程启动后我又补了 1 条 P0-2 用例、调整了 `ws_auth` 的 cookie 回退与一行超长换行；这些改动随后由上面的 **121 passed** 与 **214 passed** 两组复跑覆盖。

### 静态检查

```bash
../.venv/bin/ruff format --check <本次改动的 Python 文件>
../.venv/bin/ruff check <本次改动的 Python 文件>
```

结果：19 个文件均已格式化，ruff check 全绿。

## 五、未完成项 / 风险（如实）

1. **Web 前端未跑 TypeScript 构建**：`apps/web-dashboard` 没有 `node_modules`，本机未安装依赖（避免联网 `npm ci`）。改动已按现有严格 tsconfig 手工核对，但未实际执行 `tsc -b` / `vitest`。
2. **nginx 未跑 `nginx -t`**：本机没有 nginx 二进制，且该文件是 server 块片段，无法独立 `-t`。已按 nginx `proxy_pass` 前缀替换语义人工核对。
3. **`docs/openapi.json --check` 仍会失败**：HEAD 上 docs 本来就缺少 `claude-account`、`mcp_connectors` 等路由（已用 `git show HEAD` 复核）。本次只更新 cloud 相关条目，未把无关漂移纳入本 PR；若 CI 要求 `--check` 全绿，需要另开变更重新导出完整契约。
4. **全量后端测试已通过**（exit 0）；本机其他 worktree 的 Claude 会话同时在跑测试，可能影响耗时，但不影响结果。
5. 本次按要求**没有** commit / push / 开 PR / 升版本 / 部署；也没有触碰其它 worktree。
