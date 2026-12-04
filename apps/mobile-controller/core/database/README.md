# `:core:database`

Room + SQLCipher 的本地数据库层（FE-04）。

## 生产路径

- `FluxDatabaseFactory.create(context, accountHash, passphrase)`：
  - 文件 `flux-{accountHash}.db`，一个账号一个库；
  - 通过 `net.zetetic:sqlcipher-android` 的 `SupportOpenHelperFactory` 加密；
  - 口令来自 `:core:security` 的 `DbPassphraseProvider`（32 字节随机数，Keystore
    `flux.db.wrap.v1` 包裹）；
  - **没有**未加密的降级路径，也**没有** `fallbackToDestructiveMigration`。
- `FluxDatabase.VERSION = 1`，`exportSchema = true`，schema 导出到本模块 `schemas/`。
- 迁移占号见 `MIGRATIONS.md`。

## 本段表

`conversations`、`messages`、`composer_drafts`、`pending_operations`、
`execution_selections`、`queued_tasks`（账号服务排队任务的镜像缓存）。
05 第 3.2 节其余表留到后续 FE-04 段。

## 测试说明（重要）

SQLCipher 原生库（`libsqlcipher.so`）只在 Android 设备/模拟器上可用，JVM 单元测试无法加载，
因此：

- **DAO 测试**（`src/test`，Robolectric）使用 **不加密的 Room 内存库**，只验证 SQL、索引、
  排序与状态迁移。这是测试专用路径，不是生产路径；生产入口只有 `FluxDatabaseFactory`。
- **SQLCipher 工厂**只做编译级测试（能构造 `SupportOpenHelperFactory`，不打开数据库）；
  真正的加密打开测试需要设备，M1 起放入 `src/androidTest`。
- **迁移测试骨架**在 `src/androidTest`（`MigrationTestHelper`）。当前版本 1 为初始版本，
  没有迁移，测试标记 `@Ignore`；加入第一个迁移时去掉 `@Ignore` 并补 `1→2` 用例。

运行：

```bash
./gradlew :core:database:testDebugUnitTest
```
