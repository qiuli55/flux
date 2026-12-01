# `:core:database` 迁移编号登记表

规则见 `docs/ENGINEERING.md` 5.5.3：

- 一个账号一个库文件 `flux-{accountHash}.db`，SQLCipher 加密；
- 版本号从 **1** 开始，`exportSchema = true`，schema JSON 入库 `schemas/`；
- 要改表的包**先**在本表追加一行占号（版本 N→N+1、拥有包、PR、表变更摘要），
  经 FE-04 审过再写代码；同一时刻只允许一个未合入的占号；
- 迁移类命名 `Migration_{N}_{N+1}`，文件 `migrations/Migration_{N}_{N+1}.kt`，
  每个迁移必须有 `MigrationTestHelper` 测试；迁移后草稿与待发送队列必须完整；
- **禁止** `fallbackToDestructiveMigration*`。

## 已占号

| 版本 | 拥有包 | PR | 表变更摘要 | 状态 |
|---|---|---|---|---|
| 1 | FE-04 | 本段基线 | 初始版本：`conversations`、`messages`、`composer_drafts`、`pending_operations`、`execution_selections`、`queued_tasks` | 已合入 |

## 申请中的占号

| 版本 | 拥有包 | PR | 表变更摘要 | 状态 |
|---|---|---|---|---|
| — | — | — | — | — |

> 说明：本段只落 6 张表；05 第 3.2 节其余 15 张表由后续 FE-04 段按同样流程加入，
> 每次加表都要占号（N→N+1）。
