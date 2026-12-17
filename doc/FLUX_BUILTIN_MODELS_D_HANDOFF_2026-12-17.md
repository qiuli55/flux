# Flux 内置模型 · D 线交接（Windows 工作台 + Android 平板）

2026-12-17 · 供 D 线开发对话直接使用 · 基线 `flux@2affce54` / `flux-cloud@5d5b3e3`

**首版目标**：登录 Flux，选「Flux 内置」的一个模型，看到费用和本轮上限，充值后发出任务；
两端看到同一笔消费；在原对话换成自己的同名模型续聊，确认不再产生 Flux 消费。

主文档：`doc/FLUX_BUILTIN_MODELS_IMPLEMENTATION_2026-12-17.md` 第 4、6、7、11、13 节。

## 一、四个来源与三条线已交付的能力

| 线 | 状态 | 你能用的 |
|---|---|---|
| A 账号云账务 | ✅ `d7fba01`（145 tests） | 钱包、充值、退款、授权、设备密钥、内容承诺、outbox |
| B 模型网关 | ✅ `5d5b3e3`（356 passed） | 目录、价目版本、Run 兑换、流式推理、事件协议、RFC 9421 验签 |
| C Flux 节点 | ✅ `2affce54`（全量 2389 passed） | 来源解析、轮次受理、能力接口、受限本机通道、签名与工具事件 |
| D 双端 | ⬜ 你的活 | 选择器、充值与账单、状态与恢复 |

**默认全是模拟**：`commerce_mock=true`、`gateway_mock=true`、支付 `mock`。真实渠道、真实 New API 都未接通，界面必须如实标注「测试余额 / 模拟支付」。

## 二、你需要的接口（真实样例）

### 1. 节点能力（决定要不要显示付费入口）

`GET /api/v1/commerce/capabilities` → 本地 Flux 后端

```json
{"contract_version":1,
 "supported_sources":["native","byok","flux"],
 "runtime_backend":{"opencode":"sdk"},
 "supported_wire_apis":["chat"],
 "permission_modes":["plan","normal","full","unattended"],
 "device_binding_state":"bound",
 "supports_signed_inference":true,
 "supports_turn_queue":false,
 "commerce_enabled":true,"commerce_mock":true}
```

**规则**：`supported_sources` 不含 `flux` → 隐藏内置分组；`supports_turn_queue=false` → 运行中发送显示「本轮结束后再发」而不是排队；新端连旧节点取不到该接口 → 保留原功能、**禁止付费选择**。

### 2. 目录与报价

`GET /api/me/commerce/catalog?runtime=…&device_id=…` → 账号云

```json
{"currency":"CNY","mu_per_unit":1000000,"runtime":"opencode",
 "items":[{"offer_id":"demo-code","display_name":"Flux Demo Code","model_id":"demo-code",
   "wire_api":"chat","supported_modes":["opencode","normal"],
   "context_window":128000,"max_output":8192,
   "tools":true,"vision":false,"reasoning":false,
   "price_version":"pv_1","price_version_id":"pv_demo_1",
   "rates":{"input_mu_per_mtok":2000000,"cache_read_mu_per_mtok":500000,
            "cache_write_mu_per_mtok":0,"output_mu_per_mtok":8000000},
   "valid_from":"2026-12-17T11:51:20","valid_until":null,
   "availability":"available","availability_reason":""}]}
```

**展示换算**：`mu / 1_000_000 = 元`。上表即「输入 ¥2 / 缓存读 ¥0.5 / 输出 ¥8 每百万 token」。
**禁止用浮点累加账单**；金额跨端一律十进制整数字符串。
`availability != "available"` 时显示 `availability_reason`，不给选择。

### 3. 钱包与充值

`GET /api/me/wallet`

```json
{"currency":"CNY","balance_mu":10000000,"held_mu":0,"available_mu":10000000,
 "revision":3,"status":"active","balance_text":"10.00","held_text":"0.00","available_text":"10.00"}
```

`POST /api/me/topups`（带 `Idempotency-Key`，同键同参返回原单）

```json
// 请求
{"amount_fen":"1000","currency":"CNY","payment_method":"sandbox"}
// 响应
{"order_no":"TP20261217114601B8342DDD","status":"pending","amount_fen":1000,
 "pay_action":{"provider":"mock","pay_url":"mockpay://cashier/TP...","qr_content":"mockpay://qr/TP...?amount=1000"},
 "expires_at":"2026-12-17T12:16:01Z","wallet":{...}}
```

入账后 `status="credited"`、`credited_mu=10000000`。**支付回跳只能触发查单**，不得直接当成功。

### 4. 创建 / 切换 / 续聊（三种来源）

`POST /api/v1/tasks`（`start=false` 时只存草稿，不冻结不启动）

```json
{"description":"…","project_id":"…","agent_id":"…","start":true,"permission_mode":"normal",
 "model_source":"flux","model":"demo-code","offer_id":"offer_demo","price_version":"pv_1",
 "key_id":null,"client_request_id":"d5366083-…","client_message_id":"e18ba522-…",
 "selection_revision":1,"grant_id":"grant_first_demo","attachment_ids":[]}
```

`POST /api/v1/tasks/{id}/model`（切换，带旧版本）

```json
{"model_source":"byok","model":"deepseek-v4-pro","key_id":"5db0b79a-…","expected_selection_revision":4}
```

**三种来源互斥**：`flux` 禁 `key_id`/自定义 URL；`byok` 禁商品/授权字段；`native` 只带可选原生模型名。
**历史任务**：有 `api_key_id` → `byok`、无 → `native`，**绝不会自动变成 `flux`**。

## 三、必须实现的界面

### 模型选择器（第 4.1 节）

```
当前 Agent    OpenCode · 正常模式
Flux 内置                              可用 ¥9.944    充值
  示例代码模型    128K · 文本 · 工具                    已选择
  输入 ¥2  缓存读 ¥0.5  输出 ¥8  每百万 Token
  本轮最多 ¥0.50                                   调整上限
我的模型
  示例代码模型    自备密钥 · 工作电脑                    选择
  Agent 原生账号  已登录                              选择
  添加模型
```

- 两组并列，**同名模型必须靠来源区分**（唯一标识 = 来源 + 引用）。
- 内置详情显示：缓存写入、可能的推理用量、**实际执行节点**、数据处理范围、报价有效期。
- 无法准确计价的能力**不展示为可用**。
- 自备条目只显示掩码与节点别名，不显示明文密钥。
- 余额放内置分组头部，不主动弹充值。

### 首次选择必须确认

> 本轮所需的对话内容、项目片段和工具结果会经过 Flux 网关发送给所选模型。按实际使用扣费，本轮最多 ¥0.20。

重新选择供应范围或提高上限 → 重新确认。**登录、绑定节点、充值都不自动选中收费模型。**

### 余额与账单

- Windows：`SettingsPage.tsx` 加「余额与账单」，`BillingPage.tsx` 区分实际消费与旧用量估算。
- Android：`V2Billing.kt` 展示钱包、充值、订单、按轮消费展开；`V2Root.kt` 加账号入口。
- 账单必须显示：可用 / 冻结中 / 充值 / 按任务汇总消费 / 退款；点开看每轮每请求的分项（输入、缓存读、缓存写、输出、实扣）。
- **断网显示上次刷新时间，禁止用缓存余额批准新扣费**。
- 钱包 `revision` 单调递增，**小于当前值的响应要丢弃**。

### 任务执行中的来源标识

- 对话中标「Flux 内置 · 本轮上限 ¥…」或「我的模型 · …」。
- 任务结束显示实扣，可展开请求明细。
- 冻结期间：「预留 ¥0.20，完成后按实际用量扣除」。
- 用量缺失：「用量核对中，暂未结算」。

## 四、状态与错误文案（第 11.3 节，必须逐条实现）

| 码 | 界面动作 | 禁止 |
|---|---|---|
| `401 auth_required` | 登录后重读账号、节点、原消息 | 复用前一账号草稿或授权 |
| `402 insufficient_balance` | 显示可用/冻结/需预留，提供充值或换源 | 自动重发、自动换凭据 |
| `403 grant_denied / device_revoked` | 提示重新确认节点归属 | 靠长期设备令牌续签 |
| `409 selection_changed` | 刷新来源/模型/版本后让用户确认 | 用旧版本强覆盖另一设备 |
| `409 price_changed` | 并列旧价与新价，说明未启动未扣款 | 自动接受涨价 |
| `409 request_pending` | 显示处理中，按原请求查询 | 换新 ID 再发 |
| `409 turn_budget_exhausted` | 显示本轮已用与剩余，允许结束或明确加预算 | 静默突破上限 |
| `422 unsupported_route / unsupported_input` | 写清 Agent/协议/输入不兼容，保留草稿 | 智能换路、丢附件 |
| `429 limit_reached` | 展示限制与恢复时间 | 多开连接规避 |
| `503 channel_unavailable` | 标记供应故障，提供稍后重试 | **以余额不足为由引导充值** |
| `pending_reconcile` | 「用量核对中，已预留 ¥…」 | 把预留当实扣或说免费 |

流式开始后**不能靠改 HTTP 状态码报错**，错误要写进受控事件。

## 五、Windows 与 Android 的具体落点

### Windows / Web

- `src/api/types.ts` 加 `ModelSource`、`Offer`、`Selection`、`Grant`、`WalletSnapshot`、`TopupOrder`、`UsageBreakdown`。
- `src/api/client.ts` 的 `createTask`、`continueTask`、`start`、模型修改补稳定业务 ID（`client_request_id`、`client_message_id`、`grant_id`、`selection_revision`）。
- **云端账务单独建客户端**，不要把财务请求路由到用户配置的模型端点。
- `pages/SoloPage.tsx`、`components/agent/AgentChatPanel.tsx` 复用选择器与费用面板。
- 收银台回跳只带订单引用，**不把支付参数写进日志**。
- Electron 安装版要验：进程重启、系统睡眠恢复、SDK 子进程退出、设备密钥重新打开。

### Android

- `data/FluxApi.kt`：`createTask`、`setTaskModel`、`continueTask`、`sendMessage` 明确区分；补请求号、选择版本、授权引用。
- `data/Models.kt`、`BillingModels.kt`：加**可空**字段兼容旧服务端。
- `ui/tasks/TaskViewModels.kt`：防重复点击、保持草稿、按节点分发、处理冲突。
- `ui/v2/V2ComposerMenus.kt`：两组来源与能力标记；`V2KeyVault.kt` 只管自备。
- `data/AccountSessions.kt`：切账号时清授权引用与旧账号页面，取消旧请求。
- 断网重连、切后台、旋转、支付跳转、进程重建：**先查原消息或订单**，再恢复任务。
- **模型选择的乐观高亮不能提前改真实扣费方**，等节点确认再更新。

## 六、模拟环境能跑通的完整链路

1. 启动账号云（`uvicorn app.main:app --port 8500`）与本地 Flux 后端。
2. `GET /api/me/commerce/catalog` 拿到 `demo-code`。
3. `POST /api/me/topups`（`payment_method: "sandbox"`）→ 调 `/mock-pay` 模拟回调 → 余额 ¥10。
4. 选内置模型 → 创建任务（带 `grant_id`）→ 本地适配器 → 网关模拟流 → 结算。
5. 两端核对：同一订单、同一 Run、实扣 56,000 mu（¥0.056）、余额 ¥9.944。
6. 切到 `byok` 同名模型续聊 → 钱包不变。

## 七、验收对应（主文档第 13 节）

你负责 **D1、D2**，并配合 A/B/C 的 F 系列：

| ID | 你要做的 |
|---|---|
| D1 | Windows 完成测试充值，平板启动内置任务，断网后节点继续，重连看账单，再改自备模型 |
| D2 | 支付窗口关闭、应用重启、账号切换、付款成功未回调、弱网乱序返回 |
| F02 | 两端同时首次开通、改名、另一账号访问订单或任务 |
| F07 | 旧客户端（缺 `model_source`）打开含付费字段的任务 → 升级提示，不误扣 |

## 八、红线

- 不得用前端计算结果改变钱包，不得自行选择上游。
- 不得把「页面未收到结果」解释为「用户没发送」。
- 不得在日志、崩溃报告、埋点、截图里出现密钥、授权原文、支付签名、完整提示词、工具内容。
- 不得把模拟订单展示为真实收款。
- 换账号必须清空上一身份的列表、数字、草稿、深链接。

## 九、当前已知缺口（别当成已完成）

1. **真实 New API 未联调**，`gateway_mock=true`。真实开通需管理接口具备确定性查回能力。
2. **真实支付渠道未接**，只有 `mock`。
3. **B 侧还没发 `tool_call_delta` 帧**，`tool_call_ready` 不带 `arguments`；C 已两种都支持，但真实参数依赖 B 补齐。
4. **B 的 `issue_tool_call` 按工具名去重**，同轮两个同名工具会共用 ID，需要 B 改成按上游调用序号分配。
5. **B 未校验 `x-flux-grant` 是否等于本 Run 的 `grant_id`**。
6. **未在真机 SDK（OpenCode / Codex）上跑过**，只有协议形状与适配器测试。
7. `supports_turn_queue=false`，排队能力未接入。
