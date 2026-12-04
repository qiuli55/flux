# `:core:datastore` 偏好键登记表

规则见 `docs/ENGINEERING.md` 5.5.4 与 05 第 10 节：

- 三个文件：`flux_app`（设备级）、`flux_session`（会话级）、`flux_account_{hash}`（账号级）；
- 键名 `领域.名称`，小写下划线；
- 新增键必须先在本表登记（键、文件、类型、默认值、拥有包），再由拥有包使用；
- 0.9.x 覆盖安装迁移只做一次，版本记 `flux_app.migration_version`；以后再迁移编号 +1。

## 已登记

| 键 | 文件 | 类型 | 默认值 | 拥有包 |
|---|---|---|---|---|
| `theme.mode` | `flux_app` | string（`system` / `light` / `dark`） | `system` | FE-04（登记）/ FE-16 使用 |
| `interaction.haptics` | `flux_app` | boolean | `true` | App 交互偏好 |
| `interaction.reduce_motion` | `flux_app` | boolean | `false` | App 交互偏好 |
| `paste.always_inline` | `flux_app` | boolean | `false` | FE-04（登记）/ FE-08 使用 |
| `migration_version` | `flux_app` | int | `0`（未迁移） | FE-04 |
| `auth.tokens` | `flux_session` | string（`v1:` 加密串，不存明文） | —（未登录） | FE-04（加密）/ FE-05 使用 |
| `assistant.last_assistant_id` | `flux_account_{hash}` | string | `main` | FE-04（登记）/ FE-10 使用 |

## 文件命名

- `flux_app`
- `flux_session`
- `flux_account_{accountHash}`，`accountHash = SHA-256(cloudUrl + "\n" + accountId)` 前 16 位十六进制
  （与数据库文件命名一致，见 05 第 3.1 节）

## 账号切换与退出

- 退出登录：删除 `flux_session` 中的令牌（`auth.tokens`）与当前账号的 `flux_account_{hash}` 文件；
- 切换账号：各账号文件独立，互不覆盖；
- 卸载：系统清除。
