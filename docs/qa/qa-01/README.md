# QA-01 接口样例（前半段）

给 Flux Android App 重做第一批准备的 MockWebServer 夹具。Gradle 工程接入等 FE-00 完成后再搬进 `:core:testing`。

- 基线：`origin/main` `fae0571e73a57c810a9450fb7883bba107603581`（#70 / #71 已合入）
- 时区：Asia/Shanghai（UTC+8）
- **请勿合并，等用户同意。** 本包不发版、不部署、不 bump 版本。

## 目录

```
docs/qa/qa-01/
  README.md                 本说明
  manifest.json             已录文件清单
  pending.json              未录项（只登记，不编造响应）
  scripts/record_api_samples.py     录 Flux 后端（FastAPI TestClient + 临时 SQLite；start/continue 走 FakeDshHarness）
  scripts/record_cloud_samples.py   录账号云旧接口（/tmp 临时拷贝，绝不写原目录）
  scripts/check_sample_names.py     机械检查：文件名含 success 则 response.status 必须是 2xx
  samples/flux/             Flux 后端样例（JSON；预览图另有 .png）
  samples/cloud/            账号云已有接口样例
```

每份样例是一个 JSON 文件，字段包括：`id`、`spec_id`（对应 04 第 2.2 节编号，或 main 已有接口的稳定名）、`outcome`、`recording_mode`、`request`、`response`、`notes`。令牌、密码、验证码、邮箱、密钥、本机路径已脱敏为 `<redacted>` / `user@example.com` / `<redacted-path>`。

## 怎么重录

在仓库根目录、依赖与 `make setup` 相同的 Python 环境中：

```bash
# Flux 后端（不访问生产，不写账号服务）
PYTHONPATH=backend python docs/qa/qa-01/scripts/record_api_samples.py
python docs/qa/qa-01/scripts/check_sample_names.py

# 账号云已有接口：脚本会把 /workspace/b-account-service 拷到 /tmp，
# 用临时 SQLite + 假 SMTP 录制，结束即删除拷贝。
# 需要单独的虚拟环境（含 pyjwt / bcrypt 等，见账号服务 requirements.txt）。
# 绝不向 /workspace/b-account-service 写入，也不连接线上。
python docs/qa/qa-01/scripts/record_cloud_samples.py
```

`record_api_samples.py` 会清空并重写 `samples/` 下由它生成的 Flux 样例（保留脚本自身写出的目录结构），并在结束时自动跑 `check_sample_names.py`。重录账号云样例前请先备份或只跑云脚本（云脚本只覆盖 `samples/cloud/`）。也可单独执行检查脚本扫描全部夹具。

需要桩的成功路径（设计工作室、MCP 探活、订阅登录开始、密钥探测、DSH 开始/续写）与仓库已有测试相同，并在样例的 `recording_mode` 里标明，例如：

- `fastapi-testclient`
- `fastapi-testclient+mocked-design-studio`
- `fastapi-testclient+fake-mcp-prober`
- `fastapi-testclient+service-stub`
- `fastapi-testclient+fake-dsh-harness`（`start` / `continue` / 运行中删除 409，测试库开启 DSH + FakeDshHarness）
- `sse-formatted-from-events-poll`（见下）
- `fastapi-testclient-tmp-copy`（账号云）

`GET /api/v1/tasks/{id}/stream` 是无限 SSE，TestClient 无法自然结束。成功夹具由同一任务已录到的 `GET /events` 缓冲，按 `tasks.py` 的 `_format_task_sse` 写成 SSE 帧，并加上心跳行 `: keep-alive`。404 等错误路径是真实 HTTP 响应。

## 已录范围

### Flux 后端（04 中「已存在」且本批会用到的接口）

健康检查、执行 Agent 列表、对话 CRUD / 消息 / 取消 / 续写 / 开始 / 切换 Agent 与模型 / 前情摘要、SSE 与轮询、上传与文件下发、创作文档与交互页面（含版本冲突 409）、设计稿（工作室不可用的 503，以及用 MockTransport 得到的成功信封与预览）、密钥 CRUD 与探测、MCP 连接器、ChatGPT / Claude 订阅状态与登录桩、GitHub 状态 / OAuth 开始与失败回调 / 登出。

另按审阅报告 C6 录了 main 已有的思考档位接口（不重造）：

- `GET /api/v1/agent-runtime/thinking`
- `POST /api/v1/tasks/{id}/thinking-level`

典型错误尽量覆盖：401 `unauthenticated`、404 `not_found`、409 冲突、422 校验、设计工作室 503。401 通过配置 `FLUX_AUTH_TOKEN` 并带 `X-Forwarded-For` 模拟非回环请求录得，样例中的令牌已脱敏。

未录群聊或 `/api/v1/groups`。

文件名必须与内容一致：含 `success` 的夹具，`response.status` 必须是 2xx；错误类文件名必须是 4xx/5xx。`POST /tasks/{id}/start`、`continue` 以及运行中删除的 409，在测试库开启 DSH 并用与官方测试相同的 `FakeDshHarness` 替身录得真实成功/冲突响应，不启动真实 runtime。思考档位成功样例在创建任务时即绑定 `claude-code` Agent（DSH 只支持 on/off，不能把 high 打在默认 DSH 任务上）。若个别 HTTP 200 的响应体带业务 `status=error`（例如 MCP 探活失败），文件名写成 `success-status-error`，避免「error」被理解成 HTTP 错误。


### 账号云已有接口（main App 已在调用）

在 `/tmp` 临时拷贝 + 临时 SQLite 上录制，SMTP 为假实现：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `{cloud}/api/auth/login/token` | 成功 + 401 |
| POST | `{cloud}/api/auth/exchange` | 成功 + 无效登录码 |
| POST | `{cloud}/api/auth/token` | 续期成功 + 401 |
| GET | `{cloud}/api/devices` | 空列表、有设备、401 |
| GET | `{cloud}/api/auth/mail-status` | 发信开 / 关 |
| POST | `{cloud}/api/auth/register/send-code` | 中性成功文案 |
| POST | `{cloud}/api/auth/register/token` | 成功、409 冲突、无效验证码 |
| POST | `{cloud}/api/auth/password/forgot` | 中性成功文案 |
| POST | `{cloud}/api/auth/password/reset` | 成功、无效验证码 |
| POST | `{cloud}/api/auth/web-session` | 成功、401 |

这些是**旧接口**，响应形状保持现网约定（`TokenOut` / `OkOut` / `{"detail":…}` / 设备数组），不是新的五段式信封。

另外录了一次旧的 `POST /api/devices`（登记设备）以便带出非空列表；`device_token` 已脱敏。这不是新的 `/api/app/*` 中转。

## 未录项及原因

详见 [pending.json](pending.json)。摘要：

1. **BE-01 / BE-03 / BE-07 / BE-09 新增或扩展的接口**（如 `#14 /execution/catalog`、`#29` 重命名、`#40/#41` 可编辑项、`#77` 修改连接器，以及任务投影新字段等）：这些包正在并行开发，**待对应 BE-xx 合入后补录**，本包不编造响应。
2. **账号服务 App 专属新接口**：一律放在 `/api/app/*`（不带 v1），统一五段式信封，只放 App 专属能力——队列、设备令牌、连接器扩展、中转。连接器是 `/api/app/connectors/{id}`；中转是 `/api/app/devices/{id}/p/...`，要透传 `Idempotency-Key` 和 `X-Request-Id`；设备调用用按账号隔离的设备令牌。**这些接口还没实现，只登记为「待账号服务 CL 包实现后补录」，不编响应。** 老的 `/api/auth/*`、`/api/devices` 不动。
3. **改密码（#10）与注销 refresh token（#11）**：已裁定为账号身份接口，继续放在旧的 `/api/auth/*`（桌面端和网页也要用），**待实现后补录**，不走 `/api/app/*`。通知、推送、公开 MCP 目录若落地则在 `/api/app/*`，同样待 CL 包后补录。均不编造响应。
4. **BE-02 / BE-05 / BE-08 等本批未派的包**：`/resume`、`/operations`、助理空间、整理与提取等，合入后再补。
5. **群聊与 `/api/v1/groups`**：按裁定不录。
6. **规格 04 第 3.5 节另起的注册/找回方案**（`verification_id`、邮件链接 token 等）：已作废，改用 main 已有接口（见上）。

## 说明

- 账号云 App 专属新接口路径已按裁定登记在 `pending.json` 的 `CL-app-namespace`，等 CL 包提交 OpenAPI 后再录。`#10` 改密码、`#11` 注销 refresh 已裁定继续走 `/api/auth/*`，实现后按实际路径补录。
- 设计稿成功样例依赖上游工作室桩；预览 PNG 是 1×1 测试图，不是真实画布截图。FE 对照测试应另用设计工作室预览 HTML（审阅已要求）。
- `GET /api/v1/agents` 在空库中为 `[]`，另录了一份测试登记 claude-code / codex / opencode / dsh 后的列表，便于解码字段。
- 本包只提供夹具和重录脚本，不把 QA-01 的测试账号脚本、设备矩阵、mitmproxy 和测试钩子算作完成（那是 QA-01 后半段，要等 FE-00）。

## 安全

- 不打印、不提交真实密钥、token、私钥或密码。
- 不对线上 / 生产后端做写操作。
- 不修改 `/workspace/b-account-service`。
