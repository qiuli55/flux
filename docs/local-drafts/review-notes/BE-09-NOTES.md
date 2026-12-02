# BE-09 自定义连接器扩展 — 完成说明

分支：`feat/be-09-custom-connectors`（基线 `fae0571`，未 commit / 未 push）

## 改了哪些文件

业务代码：

- `backend/flux/core/mcp_connectors.py`
  - 连接器对象增加 `version`（新建 1，存量缺省 1）。
  - 增加认证：`auth.type` / 加密后的 `auth.secret` / `auth.hint`；复用 `KeyVaultService.seal_text/open_text`。
  - 新增 `update()`（PATCH 语义）：`expected_version` 校验、重名检查、探测通过后原位替换、version +1。
  - `add()` 支持可选 `auth`，探测时带 Authorization；探测失败不落盘。
  - `probe()` 使用已保存且解密后的认证头。
  - `servers()` 对已连接且带 Bearer 的连接器注入 `headers.Authorization`。
- `backend/flux/core/mcp_probe.py`
  - `probe(url, headers=...)`；initialize / initialized / tools/list 全部携带认证头。
  - `_http_reason()` 区分「未带认证」与「已带认证仍被拒」的中文提示。
- `backend/flux/api/v1/mcp_connectors.py`
  - 新增 `PATCH /api/v1/mcp-connectors/{connector_id}`。
  - `POST` 透传 `auth`。
- `backend/flux/schemas/api.py`
  - 新增 `McpConnectorAuth`、`McpConnectorUpdateRequest`；`McpConnectorCreateRequest` 增加可选 `auth`。
- `backend/flux/container.py`
  - 向 `McpConnectorService` 注入已有 `key_vault`。
- `backend/flux/core/agent_runtime/runtimes/cli.py`
  - OpenCode：自定义连接器写入 `headers`。
  - Codex：注入前把规范里的 `headers` 映射为 `http_headers`。
- `backend/flux/core/agent_runtime/runtimes/claude_code.py`
  - Claude：自定义连接器写入 `headers`。
- `docs/openapi.json`：用 `scripts/export_openapi.py` 重新导出（未手改，未 bump 版本）。

测试：

- `backend/tests/test_mcp_connectors.py`
- `backend/tests/test_mcp_probe.py`

## 接口行为摘要

### 连接器对象新增字段

```json
{
  "version": 1,
  "auth": {"type": "none"}
}
```

带 Bearer 时：

```json
{
  "version": 2,
  "auth": {"type": "bearer", "saved": true, "hint": "••••1234"}
}
```

`hint`：密钥长度 >= 16 时取末 4 位并加掩码 `••••`；长度 < 16 时不暴露任何位，只返回「已保存」。响应与 `public()` 不回显 `secret`。

### POST `/api/v1/mcp-connectors`

请求新增可选字段：

```json
{"name": "...", "url": "...", "auth": {"type": "none" | "bearer", "secret": "..."}}
```

- 不传 `auth` 或 `type=none` 且不带非空 `secret`：无需认证，行为与旧版一致。
- `type=none` 却带非空 `secret`（去掉首尾空白后仍非空）：422「未启用认证时不能填写密钥」，不探测、不落盘。`secret` 为 null / 缺省 / 空串 / 仅空白视为没带密钥。
- `type=bearer`：`secret` 必填，长度上限 4096；缺失 422（中文「使用 Bearer 认证时请填写认证密钥」），过长由 schema 返回 422。
- 先带认证头探测 `initialize` + `tools/list`，通过后才保存；失败 422 `validation_error`，`message`「连接器测试失败：{原因}」，`data` 为 `{url, reason, probe}`，不落盘。
- 密钥用密钥库主密钥加密后以 base64 写入连接器 JSON；存储文件与响应中均无明文。

### PATCH `/api/v1/mcp-connectors/{connector_id}`

请求：

```json
{"expected_version": 3, "name": "...", "url": "...", "auth": {...}}
```

- `expected_version` 必填；缺失 422（统一信封中文「请求参数校验失败」）。
- 与当前 `version` 不一致：409 `conflict`「连接器配置已被修改，请刷新后重试。」，旧配置保留。
- 仅自定义连接器：内置 id（github/figma/gmail/google-calendar/google-drive）与不存在 id 均 404。
- 未出现的字段沿用旧值；重名（大小写不敏感、排除自身）409 且不探测。
- 新配置先探测，通过后才原位替换并 `version + 1`；失败 422（同 POST 形态），旧 name/url/auth/status/tools/version 全部保留。实现不使用「先新增再删除」。
- `auth` 语义：
  - 省略：保留旧认证（探测使用旧密钥）。
  - `type=none`：清除已保存密钥；但带非空 `secret` 时 422「未启用认证时不能填写密钥」，旧配置保持不变。
  - `type=bearer` + `secret`：用新密钥探测并保存。
  - `type=bearer` 无 `secret`：旧配置有密钥则沿用；否则 422 中文要求填写认证密钥。
- 只改 name（url/auth 不变）也会重新探测，通过才保存。

### 运行时注入

- `servers()`：无认证 `{name: {url}}`；Bearer 时 `{name: {url, headers: {Authorization: "Bearer …"}}}`。
- OpenCode / Claude 配置写入 `headers`；Codex 写入 `http_headers`。
- 运行时配置属于本次 Run 的隔离文件，按既有逻辑收紧权限；连接器持久化 JSON 中无明文密钥。

## 跑过的测试与结果

在 `/workspace/flux-be-09/backend` 下：

```bash
flock /workspace/.pytest.lock /workspace/flux/.venv/bin/python -m pytest \
  tests/test_mcp_connectors.py tests/test_mcp_probe.py -q
```

结果：43 passed（1 个 Starlette/httpx 弃用 warning，与本次改动无关）。

覆盖：

- POST 无 auth 仍先探测后保存、失败不落盘（原用例保持通过）。
- POST bearer：探测带 Authorization、磁盘无明文、响应有 type/saved/hint、version==1。
- POST bearer 缺 secret：422，不落盘。
- POST bearer 探测失败：422，文件不存在，无明文。
- PATCH 成功：id 不变、version +1、GET 可见新值；旧 expected_version 再提交 409 且配置不变。
- PATCH 探测失败：旧 name/url/auth/version/status 不变。
- PATCH 缺 expected_version：422。
- PATCH 内置 / 未知 id：404。
- PATCH 改名冲突：409，探测未被调用。
- 重新 probe 使用已保存密钥（假 prober 记录到 Authorization）。
- `servers()` / OpenCode / Claude / Codex 在 Bearer 时含 Authorization；无认证时只有 url。
- 存量无 auth/version 的 JSON 可加载（version 视为 1）并可被 PATCH。
- probe 401/403 文案：未认证提示可填写认证方式；已认证提示核对认证密钥。

其他检查：

```bash
/workspace/flux/.venv/bin/python -m ruff format --check <changed py>
/workspace/flux/.venv/bin/python -m ruff check <changed py>
# 9 files already formatted / All checks passed

cd /workspace/flux-be-09
/workspace/flux/.venv/bin/python scripts/export_openapi.py
/workspace/flux/.venv/bin/python scripts/export_openapi.py --check
# 契约一致
```

## 未测项

- 未对真实需要 Bearer 的外部 MCP 服务器做联网联调（单测用 MockTransport / 假 prober）。
- 未跑全量 pytest（按任务要求只跑相关单测）。
- 未做 App 端（FE）联调：`auth.saved/hint`、`version`、PATCH 冲突提示的客户端展示。
- 未验证真实 Codex / OpenCode / Claude CLI 对生成配置的读取；测试只断言生成内容符合各自字段名（Codex 用 `http_headers`，另外两端用 `headers`）。
- 未做密钥轮换/主密钥丢失场景的端到端验证；运行时注入对单条解密失败会跳过该连接器并记 warning。

## 需要产品拍板

1. **03 第 13.2 节的「幂等标识」本包未实现**：任务明确要求本包不发明新的幂等协议，只实现 `expected_version`。若产品要求 PATCH 也带客户端幂等键（类似 `client_operation_id`），需另立字段与语义。
2. ~~`auth.type=none` 携带 `secret` 的处理~~：已由产品裁定改为 422（见下方「产品裁定跟进」）。
3. ~~密钥掩码文案~~：已由产品裁定；短密钥 hint 固定为「已保存」，长密钥保持 `••••abcd`（见下方「产品裁定跟进」）。

## 产品裁定跟进

按产品对 PR #73 的两项代码裁定调整（未 commit）：

### 1. `auth.type=none` 携带非空 secret → 422

- `_normalize_auth`（POST/add）与 `_resolve_update_auth`（PATCH/update）在探测、保存、清除旧密钥之前统一校验：
  `type=none` 且 `secret` 去掉首尾空白后非空时抛 `ValidationError("未启用认证时不能填写密钥")`（API 422）。
- `secret` 为 `null`（Pydantic `model_dump()` 未填时的取值）、缺省、`""` 或仅空白仍合法，不会误报。
- 删除了原先「`type=none` 时忽略并丢弃 secret」的逻辑与注释；同步更新 `McpConnectorAuth`、创建/更新请求的 schema 文档字符串与字段描述。
- 合法的 `auth: {"type": "none"}`：POST 保存为无认证；PATCH 清除已保存密钥。
- PATCH 校验发生在重名检查之后、探测之前；拒绝时旧 name/url/auth/version 完全不变，探测次数不增加。

### 2. 短密钥 hint 不再露出末四位

- `_mask_secret`：长度 >= 16 时仍为 `••••` + 末 4 位；长度 < 16 时仅返回「已保存」。
- 长度按原文计算（不 strip），与落盘保存的密钥一致；落盘 `auth.hint` 与 `public()` 一致。
- 响应形状不变：`{"type":"bearer","saved":true,"hint":"..."}`。

### 测试与结果

在 `/workspace/flux-be-09/backend` 下：

```bash
flock /workspace/.pytest.lock /workspace/flux/.venv/bin/python -m pytest \
  tests/test_mcp_connectors.py tests/test_mcp_probe.py -q
```

结果：53 passed（1 个 Starlette/httpx 弃用 warning，与本次改动无关）。新增/改写覆盖：

- POST `type=none` + 非空 secret：422 精确文案，不探测、不落盘；仅空白视为没带密钥可通过。
- PATCH `type=none` + 非空 secret：422，旧 name/url/auth/version 不变，旧密钥仍可用，探测次数不增加。
- 对照：POST `type=none`（secret 为 null）成功保存无认证；PATCH `type=none`（secret 为 null）清除密钥。
- 8 位短密钥 POST/PATCH：hint == "已保存"，不出现末四位，磁盘无明文；16 位密钥 hint 仍为 `••••mnop`。
- API 层同样覆盖上述 422 / 对照 / 短密钥场景。

格式与契约：

```bash
ruff format && ruff check   # 通过
cd /workspace/flux-be-09
python scripts/export_openapi.py && python scripts/export_openapi.py --check
# 已重新导出（description 有变化），--check 契约一致
```
