# SSH 库 PR-1（修订）：密文存储放进 B 机账号服务（仅方案，未写代码）

> 依据：产品 2026-12-02 对 Q1 的更正：SSH 库直接加进 B 机账号服务，允许为此改账号服务代码，只改 SSH 库需要的部分。另有产品和「开发」并行协调的补充要求。
> 已通过的总方案见 `SSH-库方案.md`。本文件只替换其中的 §2（后端）和 §6 里的 PR-1，并补充部署和并行协作部分。加密结构（§1）、桌面端（§3）、Agent（§4/§4A）都不变。
> 本次只读调查：没有改代码、没有提交、没有推送，也没有连接 B 机或任何生产主机。只在本机副本跑过一次现有测试（基线 **114 passed**）。

---

## 0. 结论先说

1. **账号服务是什么**：`/workspace/b-account-service` 是 B 机 `/opt/flux-cloud` 的本机工作副本，**不是 git 仓库**。GitHub 上也没有对应仓库（`gh repo list qiuli55` 里只有 flux、flux-bot、fluxbot-app 等，没有账号服务）。技术栈是 Python 3.13 + FastAPI + SQLAlchemy 2.1 + PyJWT + bcrypt + cryptography。数据库默认是 SQLite（`/var/lib/flux-cloud/flux-cloud.db`，WAL 模式，`foreign_keys=ON`）。**没有 alembic**：表结构靠 `Base.metadata.create_all` 建表，再用 `db._add_missing_columns()` 手工补列。线上由 systemd 单进程 uvicorn（`127.0.0.1:8500`）运行，nginx 反代 `flux.qiuli55.top`。
2. **鉴权**：直接用账号服务自己的 access token（HS256 JWT，claim 是 `sub=str(user_id)`、`typ="access"`，有效期 30 分钟）。账号 id 是**整数** `users.id`，所以 vault 表直接用外键 `user_id → users.id ON DELETE CASCADE`，原方案里的 `account_id String(64)` 不再需要。
3. **原方案的「权威端 / 本机端」两种模式取消**。Flux 后端不再存 vault 数据，只保留一个**很薄的本机转发**。推荐保留转发、不让桌面端直连，理由见 §3。
4. **拆成两个 PR**：
   - **PR-1A（账号服务）**：4 张 `ssh_vault_*` 表和 `/api/ssh-vault/*` 接口（路由前缀的取舍见 §2.2），外加限流、日志脱敏、再验证和金丝雀测试。预计 2–2.5 天。
   - **PR-1B（flux 仓库）**：本机后端 `/api/v1/ssh-vault/*` 转发和 OpenAPI。预计 1–1.5 天。
   - 两个能力开关列（`ssh_connect`、`manage_ssh_library`）留在 Flux 后端，放到 **PR-6**，用一个迁移一起加，不放进 PR-1。
5. **账号服务改动范围**：新建一个 `app/ssh_vault/` 包和两份测试。共享文件只改两个，而且**只追加，不改别人的行**：`app/main.py` 追加 2 行，`app/models.py` 末尾追加 1 行。`db.py`、`auth.py`、`schemas.py`、`config.py`、`security.py`、`ratelimit.py`、`deploy/*` 和 `web/*` 一律不动（§5）。
6. **最大风险是「没有 git，还有两方并行改」**：本机副本里已有 11-30 新增的 github/mcp 连接器代码，它们在 B 机上是否已部署，我核实不了。如果直接拿整个副本去部署，可能把别人还没上线的改动一起带上去。我的建议见 §6：先建一个私有 git 仓库，这需要用户拍板；在那之前用「各自副本 + 基线清单 + 补丁 + 部署互斥」的办法。

---

## 1. 调查结果：账号服务的仓库、技术栈和部署

| 项 | 实际情况 |
| --- | --- |
| 位置 | `/workspace/b-account-service`（本机工作副本）。B 机部署副本是 `/opt/flux-cloud`（`docs/flux-authz-audit-2026-10-23.md` 里写着「B 机部署副本，非 git 仓库」） |
| 版本管理 | **没有**。`git status` 报 not a git repository。GitHub 上 `qiuli55` 名下没有账号服务仓库。记忆里也记着：「account service is not committed to GitHub；2026-11-28 用户授权完善并部署，但不要提交 git」。目录里只有手工备份 `backup-20261106-195744/`、`backup-20261108-223650/` |
| 本机基线指纹 | `app tests deploy docs requirements.txt`（不含 `__pycache__`）逐文件 sha256 后再取一次 sha256，得到 `5b97a1d6cc8a…4f14098`（2026-12-02 01:1x，北京时间）。改动前会把它存成基线清单 |
| 语言和框架 | Python 3.13，FastAPI 0.165，SQLAlchemy 2.1.9，Pydantic 2.14，PyJWT 2.15，bcrypt，cryptography 50，httpx。`requirements.txt` 里没有 alembic，也没有 ruff |
| 入口 | `app/main.py`：lifespan 里先 `init_db()`，然后注册 9 个路由：auth、devices、logs、memory、billing、context、models、github_connectors、mcp_connectors。生产环境（`FLUX_CLOUD_ENV=prod`）关闭 `/api/docs` 和 `/api/openapi.json` |
| 数据库 | `settings.database_url`：没设 `FLUX_CLOUD_DATABASE_URL` 时用 `sqlite:///{data_dir}/flux-cloud.db`。env 示例里只有 `FLUX_CLOUD_DATA_DIR`，所以线上**大概率是 SQLite**，部署时还要只读核实一次。连接时会设 `journal_mode=WAL`、`synchronous=NORMAL`、`foreign_keys=ON` |
| 表结构演进 | **没有迁移工具**。`init_db()` 先 `create_all`，再调 `_add_missing_columns()`：只对 SQLite 生效，按列名检查后 `ALTER TABLE ADD COLUMN`，目前涉及 `login_codes`、`users`、`user_sessions` |
| 时间 | 统一存 UTC 的 naive datetime，对外输出时由 schemas 补 `Z` |
| 鉴权 | `app/deps.py:get_current_user`：从 `Authorization: Bearer` **或** Cookie `fx_at` 取 token，`decode_token` 校验 HS256，要求 `typ=="access"`，`int(sub)` 查 `users` 表，并要求 `is_active`。access token 的 payload 只有 `{sub, typ, iat, exp}`，**没有 sid，也没有 auth_time**，签发后不能单独吊销，到期（默认 30 分钟）自然失效。设备令牌不是 JWT（库里只存 sha256），内部接口用 A 机 HMAC（`internal_auth.py`） |
| refresh | `/api/auth/token` 会轮换 refresh token。旧 token 在 30 秒宽限期内重试会拿到同一个后继，超过 30 秒再用旧 token，整条会话会被吊销 |
| 限流 | `app/ratelimit.py`：进程内滑动窗口，用 `enforce(bucket,key,limit,window)` / `enforce_ip`，超限返回 429 加 `Retry-After`。**进程一重启计数就清零**。`client_ip()` 只信 uvicorn `--proxy-headers` 解析出来的地址。登录失败锁定在 `login_lockout.py`，也是进程内计数 |
| 审计 | `app/audit.py:record_security_event` 写 `security_events` 表，会过滤掉键名里带 token、password、secret 等字样的字段 |
| 日志 | 用 `logging.basicConfig(INFO)`，各模块用 `flux_cloud.*` logger。uvicorn 的访问日志按默认配置会记录请求行（方法、路径、查询串），不记录请求体 |
| 测试 | `tests/` 下 12 个文件，用 pytest + `TestClient`。`conftest.py` 会设好测试数据目录和测试密钥。基线结果 **114 passed，11 warnings，约 55 秒** |
| 部署 | `deploy/flux-cloud.service`：`User=ubuntu`，`WorkingDirectory=/opt/flux-cloud`，`EnvironmentFile=/etc/flux-cloud.env`，`/opt/flux-cloud/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8500 --proxy-headers --forwarded-allow-ips=127.0.0.1`，`Restart=always`，`UMask=0077`。`deploy/nginx-flux-cloud.conf`：`location /` 全部转发到 8500，`client_max_body_size 80m`。按记忆，线上 nginx 还另有 `/mobile/` 转到 A 机，示例里没写。之前的部署方式是：从 A 机用 `shanghai.pem` 登录 B 机，手工拷代码后重启。没有部署脚本，也没有 CI |
| Flux 怎么连它 | `backend/flux/cloud/session.py`：`CloudClient(base_url)`，默认 `settings.cloud_base_url="https://flux.qiuli55.top"`，可以用环境变量 `FLUX_CLOUD_BASE_URL` 覆盖。登录（`/api/auth/login/token`）**强制要求 https**；续期用 `/api/auth/token`。会话保存在 `~/.flux/cloud.json`（0600），桌面端通过 `FLUX_CLOUD_SESSION_FILE` 指向数据目录。本机后端用共享的 `FLUX_CLOUD_SECRET_KEY` 在本地验签 access token（`flux/api/auth.py:is_cloud_access_token`）。`api/v1/cloud.py:_refresh_if_expired` 负责续期。`memory_sync.py` 走的是**设备令牌**（`/etc/flux-device-credentials`，A 机 flux-server 用），不走用户会话 |

**本次没有读取**：`/etc/flux-cloud.env`、`/workspace/flux-cloud-smtp-fill.env`，以及任何密钥文件。

---

## 2. PR-1A：账号服务里的设计

### 2.1 表结构变更方式（回应补充要求①）

**做法：只新增表，不改老表，所以完全不需要迁移工具。**

- 4 张表都是**新表**，统一用 `ssh_vault_` 前缀：`ssh_vault_vaults`、`ssh_vault_keyslots`、`ssh_vault_entries`、`ssh_vault_access_events`。原方案里的 `ssh_vaults` 改名为 `ssh_vault_vaults`，满足统一前缀。
- 模型写在新文件 `app/ssh_vault/models.py` 里，继承同一个 `app.db.Base`。在 `app/models.py` **末尾追加一行**：`from .ssh_vault import models as _ssh_vault_models  # noqa: E402,F401`。这样 `init_db()` 里原有的 `from . import models` 会顺带注册这 4 张表，`create_all` 启动时就会自动建好。
- **执行顺序**：服务启动 → lifespan → `init_db()` → `create_all`（新建 4 张表，已经存在就跳过，可以重复执行）→ `_add_missing_columns()`（原有逻辑，与 vault 无关）。
- **不动 `db.py`，也不往 `_add_missing_columns()` 里加任何东西**。以后如果 vault 表要加列，我会在 `app/ssh_vault/schema.py` 里放一个只管 `ssh_vault_*` 表的补列函数，在 vault 路由首次加载时调用（同样只做 `ADD COLUMN`，可以重复执行），不和「开发」争用 `_add_missing_columns()`。第一版用不上这个函数，先不写。
- 外键：`ssh_vault_vaults.user_id → users.id ON DELETE CASCADE`；keyslots 和 entries 指向 `ssh_vault_vaults.id`，也是 `ON DELETE CASCADE`；access_events 的 `user_id → users.id`，同样 `ON DELETE CASCADE`。因为连接时已经开了 `PRAGMA foreign_keys=ON`，注销账号时 `delete(User)` 会级联清掉整个库。`github_connections` 和 `mcp_connections` 现在也是靠级联删除的，`auth.py:delete_account` 并没有逐表列出它们，所以**不需要改 `auth.py`**。PR-1A 会加一条测试证明「注销账号后 4 张表里该用户的行都是 0」。这条测试之所以必须有：SQLite 在删掉最大 id 后可能复用这个 id，如果库没删干净，新账号就可能「继承」旧账号的密文。如果测试证明级联不可靠，再改成在 `delete_account` 里追加删除语句，到时先报产品。

**如果要引入编号化迁移**（不建议放在 PR-1 里做）：

| 方案 | 影响 |
| --- | --- |
| alembic | 需要在 `requirements.txt` 加依赖，B 机 venv 要装包；线上老库要先 `alembic stamp` 一个基线，并把现有 `create_all` + `_add_missing_columns` 的结果固化成首个迁移；要改 `db.py` / `main.py` 的启动流程；「开发」正在改的表也得一起迁进来。属于全服务级别的改动 |
| 轻量自研（`schema_migrations` 表 + `app/migrations/NNNN_*.py`，启动时按编号执行） | 不加依赖，但同样要改 `db.py` 的启动流程，还要和「开发」约定编号分配 |

建议等账号服务有了 git 仓库以后，由我和「开发」单独开一个联合 PR 来做，并且只在两边都不改表的窗口期做。这个 PR 不包含它。

### 2.2 路由前缀（回应补充要求②）

| 写法 | 优点 | 缺点 |
| --- | --- | --- |
| A. `/api/ssh-vault/*` | 和账号服务现有的 9 组路由（`/api/auth`、`/api/memory`、`/api/connectors/github`……）风格一致；nginx `location /` 已经覆盖，不用核对线上 nginx | 和产品写的 `/api/v1/ssh-vault/*` 字面上不一致 |
| B. `/api/v1/ssh-vault/*` | 和产品文字、Flux 后端的 `/api/v1` 风格一致 | 账号服务里会出现唯一一组带 v1 的路由。线上 nginx 有示例里没写的 location（例如 `/mobile/` 转 A 机），部署前还得只读核实 `/api/v1/` 没有被别的 location 抢走 |

**推荐 A**：账号服务对外用 `/api/ssh-vault/*`。**桌面端和工作台看到的接口仍然是 `/api/v1/ssh-vault/*`**，由 Flux 本机后端提供（PR-1B 的转发），所以产品要求的 `/api/v1/ssh-vault` 在 Flux 这一侧照样成立。如果产品坚持账号服务也带 v1，只需要改路由前缀这一个字符串，工作量没有差别，但部署前要多核实一次线上 nginx。下文以 A 为准。

### 2.3 表结构

时间都按 UTC naive datetime 存，和现有约定一致。UUID 用 `String(36)` 存（兼容 SQLite）。

**`ssh_vault_vaults`**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | String(36) PK | vault_id，由客户端生成的 UUIDv4，服务端校验格式 |
| user_id | Integer FK users.id CASCADE，unique | 一个账号一个库 |
| format_version | Integer | 1 |
| key_epoch | Integer | 每次轮换加 1 |
| seq | BigInteger | 库级单调计数，作为增量同步的游标 |
| manifest | LargeBinary nullable | 加密的 manifest 信封 |
| created_at / updated_at | DateTime | |

**`ssh_vault_keyslots`**：id（String(36) PK）、vault_id（FK CASCADE）、kind（String(16)：`password` / `recovery`，`(vault_id, kind)` 唯一）、key_epoch、kdf（String(32)）、kdf_params（JSON，只接受 `{m,t,p,len}` 这几个整数）、salt（LargeBinary，16 B）、envelope（LargeBinary）、created_at。

**`ssh_vault_entries`**：id（String(36) PK，由客户端生成）、vault_id（FK CASCADE）、revision（BigInteger，`(vault_id, revision)` 建索引）、key_epoch、deleted（Boolean，墓碑）、envelope（LargeBinary nullable，单条 ≤ 64 KiB + 信封头）、updated_device（String(64)，不透明的设备 id）、created_at / updated_at。

**`ssh_vault_access_events`**（限流和审计，不放任何秘密）：id（Integer PK）、user_id（FK CASCADE，建索引）、device_id（String(64)）、ip_hash（String(64)，算法是 `HMAC-SHA256(secret_key, "ssh-vault-ip|"+client_ip)`，不存原始 IP）、kind（String(24)：`slot_fetch` / `unlock_fail` / `unlock_ok` / `reauth_ok` / `reauth_fail` / `rotate` / `reset`）、created_at（建索引）。每次写入时顺手删掉该用户 30 天以前的行，不需要定时任务。

上限：每库 500 条，单个请求体 ≤ 2 MiB（vault 路由自己检查 `Content-Length`，读取请求体时也按上限截断；nginx 的 80m 不用改），超出返回中文 413 / 422。

### 2.4 接口（前缀 `/api/ssh-vault`，路由文件 `app/ssh_vault/router.py`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/ssh-vault` | `{exists, vault_id, format_version, key_epoch, seq, entry_count}` |
| POST | `/api/ssh-vault` | 建库 `{vault_id, key_epoch:1, keyslots[2], manifest}`，已存在返回 409 |
| GET | `/api/ssh-vault/keyslots` | 返回两个槽。**受限流**，每次调用记一条 `slot_fetch` |
| POST | `/api/ssh-vault/unlock-events` | `{ok, via}`，由客户端自愿上报 |
| GET | `/api/ssh-vault/entries?since=&limit=` | 增量拉取，包括墓碑 |
| PUT | `/api/ssh-vault/entries/{id}` | `{base_revision, key_epoch, envelope, manifest}`。版本不符返回 409 `ssh_vault_conflict`，并附上服务端当前的信封；epoch 不符返回 409 `ssh_vault_epoch_changed` |
| DELETE | `/api/ssh-vault/entries/{id}?base_revision=` | 写墓碑 |
| POST | `/api/ssh-vault/entries:batch` | 导入用，单个事务，逐条检查 base_revision |
| POST | `/api/ssh-vault/rotate` | 必须覆盖全部未删除的条目，否则返回 422。单个事务，并且**需要再验证令牌**（见下） |
| POST | `/api/ssh-vault/reauth` | **新增**。`{password}` → `{reauth_token, expires_in:600}`。见下 |
| POST | `/api/ssh-vault/reset` | `{confirm:"清空重建", reauth_token}`，删除整个库 |

- **出错格式**：沿用现有 `HTTPException(detail=…)` 的写法，detail 用 `{code, message(中文), …}`，例如 `{"code":"ssh_vault_conflict","message":"这个条目已在其他设备上修改，两边的版本都已保留",…}`。
- **只接受 Bearer**：vault 路由用自己的依赖（`app/ssh_vault/auth.py`）。它**只读 `Authorization: Bearer`，不读 Cookie `fx_at`**，然后调用现有的 `security.decode_token` 校验 `typ=="access"`，再查用户并检查 `is_active`。这只是调用现有函数，不修改它们。理由：账号服务的 CORS 对回环来源开了 `allow_credentials`，如果允许 Cookie，本机任何 `localhost` 网页都可能借用户在浏览器里的登录态写库或删库。设备令牌和 A 机 HMAC 都**不能**访问 vault。
- **再验证（`/reauth`）**：access token 里没有 auth_time，没法判断「最近 10 分钟登录过」（Q6）。所以改成「10 分钟内重新验证过登录密码」：`security.verify_password` 通过后，签发一个 10 分钟有效的 JWT，`typ="ssh_vault_reauth"`、`sub=user_id`，在 vault 模块里用 `jwt.encode(..., settings.secret_key)` 签，不改 `security.py`。`reset` 和 `rotate` 必须带上它。这个 typ 既不会被账号服务的 `get_current_user` 当作 access token，也不会被 Flux 本机后端的 `verify_hs256` 当作 access token。
  - 同一个接口还顺带解决了 **Q5「同步密码不能等于登录密码」**。原方案是走 `CloudClient.login`，那样会新建一条会话，还可能触发「新登录」安全邮件。改成走 `/reauth` 以后，只验证密码、不建会话，比较仍然在本机做，同步密码不会出本机。
  - 限流：每个 IP 沿用 `enforce_ip(request,"login",settings.login_rate_per_min,60)`；每个账号用 `enforce("ssh_vault_reauth", user_id, 5, 600)`，同时记 `reauth_fail` 事件。不复用 `login_lockout`，以免影响正常登录。
  - 没有密码的账号（`password_hash` 为空）用中文提示「请先在账号页设置登录密码」，见 §8 Q3。
- **限流**：
  - `keyslots`：每账号每小时 10 次、每天 30 次，每个 `device_id` 每小时 5 次。这项**按 `ssh_vault_access_events` 表计数**，重启也不会清零，比进程内计数可靠。
  - 写接口每账号每分钟 120 次，读接口每分钟 60 次，`unlock-events` 每小时 30 次。这几项用现有的 `ratelimit.enforce`，是进程内计数，重启会清零，可以接受。
- **校验信封格式**：服务端要求信封以 `FSV1` 开头，并检查 version / alg / kind 是否合法、nonce 和 tag 的长度是否正确、kind 是否和接口对应（条目 = 1，槽 = 2/3，manifest = 4），不合法就返回 422「密文格式不正确」。这能挡住客户端 bug 把明文（例如 PEM 文本）直接发上来。
- **安全通知**：`rotate` 和 `reset` 成功后，调用现有的 `mail.send_security_notice` 发一封中文通知（尽力而为，发不出去也不影响主流程），同时调用 `record_security_event(event="ssh_vault_rotate"/"ssh_vault_reset")`，不带 detail。只是调用现有函数，不修改它们。
- **数据导出和账号页**：第一版**不改** `auth.py:_build_export` 和 `web/account.*`（见 §8 Q4、Q5）。

### 2.5 日志脱敏

- vault 模块用 `flux_cloud.ssh_vault` 这个 logger，只记 `op=put user=<id> entry=<uuid> rev=<n> size=<bytes>` 这类字段，**从不**记录请求体、响应体、信封、salt、密码或 reauth_token。
- uvicorn 访问日志只有请求行，路径里只有随机 UUID 和 `since` 数字，不含秘密。
- **避免 422 回显**：Pydantic 的 422 响应会带上原始输入 `input`。对于 `/reauth`，请求体会在路由里手工解析：长度和类型不对时返回固定的中文 400，不用 Pydantic 自动生成的 422，免得密码被原样带进响应，或者被上游代理记下来。这样也不需要改 `main.py` 里的全局异常处理。
- 写进 `security_events` 的内容会经过现有的 `_safe_detail` 过滤，而且 vault 只传事件名，不传 detail。

### 2.6 测试（新文件，不改现有测试）

- `tests/test_ssh_vault.py`：建库、重复建库返回 409、增量拉取（包括墓碑）、409 冲突时附带服务端信封、epoch 变化、batch 事务回滚、rotate 必须全覆盖且是原子操作、reset 必须有 reauth、跨账号越权全部 404、设备令牌和 Cookie 都被拒、keyslots 限流在重启后仍然生效（重建 app 后计数还在）、500 条和 2 MiB 上限、信封格式校验、**注销账号后 4 张表都清零**、用 SQLite 两个线程同时 PUT 同一条时只有一方成功。
- `tests/test_ssh_vault_canary.py`：在测试里用 `cryptography` 的 ChaCha20-Poly1305 加密固定的「金丝雀主机、用户名、私钥、密码」明文，套进 FSV1 信封后走完整流程；`/reauth` 用金丝雀登录密码。然后扫描 SQLite 主文件和 `-wal`、全部响应、`caplog`、`security_events` 表，**明文金丝雀和 reauth 密码都必须是 0 次**。
- 合入前在本机副本跑全量测试，基线 114 条加上新增用例都要通过。

---

## 3. 本机转发还是桌面端直连（推荐：**保留 Flux 本机后端转发**）

| | 本机转发（推荐） | 桌面端主进程直连账号服务 |
| --- | --- | --- |
| 令牌放在哪 | 只在 Python 一侧（`~/.flux/cloud.json`），Electron 主进程不碰 access token 或 refresh token | 主进程要拿到 access token，还得自己续期 |
| refresh 轮换 | 复用 `api/v1/cloud.py:_refresh_if_expired`，续期只有一个入口 | **会有两方各自续期**。账号服务的 refresh 是轮换制，旧 token 过了 30 秒宽限期再用，整条会话会被吊销，两方并发续期很容易把用户踢下线 |
| 额外开销 | 本机多一跳（回环），转发代码大约 150 行 | 没有 |
| 秘密可见性 | 本机后端只看得到密文，不解析，也不缓存 | 一样 |

**转发的设计（PR-1B）**：

- Flux 后端新建 `backend/flux/api/v1/ssh_vault.py` 和 `backend/flux/cloud/ssh_vault_relay.py`。把 `/api/v1/ssh-vault/*` 原样转到 `{cloud_base_url}/api/ssh-vault/*`，带上 `Authorization: Bearer <cloud.json 里的 access>` 和 `X-Flux-Device-Id`（格式校验后透传）。
- 请求体上限 2 MiB，超时 20 秒。状态码和 `detail` 原样透传。账号服务连不上时返回中文 502「暂时连不上 Flux 账号服务」；本机没登录时返回 401「请先登录 Flux 账号」。
- **转发口令**：转发接口只接受 Electron 主进程启动后端时生成的随机口令。主进程通过环境变量 `FLUX_SSH_VAULT_RELAY_KEY` 传给后端，请求时放在 `X-Flux-Vault-Relay` 头里，后端用常量时间比较。渲染进程拿不到这个口令，本机其他进程也就不能借这个转发去删条目。没有配置口令时，转发接口直接关闭，返回 403「SSH 库只能在桌面端使用」。这样 A 机 flux-server 和 Web 自然都用不了（Web 放第二版）。主进程这一侧的接线（`main.ts` 第 1102 行附近设置环境变量）放进 PR-3。
- 开发环境里，`CloudClient` 只接受 https，这条规则对**转发**有一个例外：只有当 base_url 是回环地址（`127.0.0.1` / `localhost`）时才允许 http，方便本机联调。
- 后端不打印请求体和响应体；`httpx` 不开 debug，出错只记状态码。
- 测试用 `httpx.MockTransport` 模拟上游（仓库里已经在用），覆盖：口令校验、续期只走一个入口、状态码透传、超限、上游不可达，以及金丝雀明文不出现在 `caplog` 里。
- 重新导出 OpenAPI，后端 CI 的契约检查要能通过。

---

## 4. 重新拆分的 PR 和工作量

| # | PR | 仓库 | 内容 | 工作量 |
| --- | --- | --- | --- | --- |
| 1A | 账号服务：SSH 库密文存储 | 账号服务（交付方式见 §6） | §2 全部内容 | 2–2.5 天 |
| 1B | Flux：本机转发 | `qiuli55/flux`，从最新 main 开 | §3。**没有迁移**，不修改 OpenAPI 以外的任何契约 | 1–1.5 天 |
| 2 | 加密共享包 | flux | 不变 | 2–2.5 天 |
| 3 | 桌面主进程 vault | flux | 不变，另加转发口令的接线；联调时在本机起一个账号服务实例 | 3–4 天 |
| 4、5 | 页面、SSH 终端 | flux | 不变。另外，原 Q5 改为调 `/reauth`，不再走 `CloudClient.login` | 7–9 天 |
| 6 | Agent 连接 | flux | 加一个迁移，**同时**给 `agent_capabilities` 加 `ssh_connect` 和 `manage_ssh_library` 两列（都默认 false） | 3 天 |
| 7 | Agent 管理 SSH 库 | flux | 依赖 PR-6 里的那一列 | 3–4 天 |

- 第一版合计约 **21–27 个开发日**，比原来多大约 1 天，因为多了一层转发和再验证接口。
- 依赖关系：1A 和 1B 可以并行开发；1B 的集成测试连本机起的 1A 实例。**1B 可以先合入 main**：没有 UI 入口时它不会被调用，没有配置口令时直接 403。
- **生产可用的前提是 1A 部署到 B 机**，这一步必须先告诉产品并得到用户同意。
- 开发阶段的本机联调方式：
  - 用 1A 的工作副本起账号服务：`FLUX_CLOUD_ENV=dev`，数据目录和临时密钥都放在 `/workspace/flux-ssh-vault-dev/`，监听 `127.0.0.1:8500`。
  - Flux 后端设 `FLUX_CLOUD_BASE_URL=http://127.0.0.1:8500`，并设同一个开发密钥。
  - 全程不碰 B 机和 `/etc/flux-cloud.env`。

---

## 5. 账号服务会改动的文件（回应补充要求③）

**新建**（都是我独占的文件）：

| 文件 | 作用 |
| --- | --- |
| `app/ssh_vault/__init__.py` | 包说明 |
| `app/ssh_vault/models.py` | 4 张 `ssh_vault_*` 表 |
| `app/ssh_vault/schemas.py` | 请求和响应模型（不往共享的 `app/schemas.py` 里加） |
| `app/ssh_vault/envelope.py` | 校验 FSV1 信封头（只检查结构，不解密） |
| `app/ssh_vault/auth.py` | 只认 Bearer 的依赖；签发和校验 reauth JWT |
| `app/ssh_vault/limits.py` | 按事件表计数的限流，加上对 `ratelimit.enforce` 的调用 |
| `app/ssh_vault/service.py` | 事务、seq/revision、冲突、rotate、reset |
| `app/ssh_vault/router.py` | `APIRouter(prefix="/api/ssh-vault")` |
| `tests/test_ssh_vault.py` | 功能、越权、并发、级联删除 |
| `tests/test_ssh_vault_canary.py` | 金丝雀测试 |

**修改**（共享文件，只追加，不改动和移动任何已有的行）：

| 文件 | 追加内容 |
| --- | --- |
| `app/main.py` | 在 import 区最后追加 1 行 `from .ssh_vault.router import router as ssh_vault_router`；在最后一个 `app.include_router(...)`（现在是第 98 行 mcp_connectors）之后追加 1 行 `app.include_router(ssh_vault_router)`。**不改**现有的 `from .routers import (...)` 元组 |
| `app/models.py` | 文件末尾追加 1 行 `from .ssh_vault import models as _ssh_vault_models  # noqa: E402,F401`，用来注册表 |

**明确不动**：`app/db.py`（包括 `_add_missing_columns`）、`app/routers/*`（包括 `auth.py` 的注销和导出）、`app/schemas.py`、`app/config.py`（不加新的环境变量，常量写在 vault 模块里）、`app/security.py`、`app/ratelimit.py`、`app/audit.py`、`app/mail.py`、`app/login_lockout.py`、`app/web/*`、`deploy/*`（不需要改 env、nginx 或 systemd）、`requirements.txt`（**不加依赖**；服务端不需要加密库，测试用的 `cryptography` 已经在依赖里）、`docs/`，以及两个 `backup-*` 目录。最终交付时附上「基线清单 → 新清单」的逐文件 sha256 对比，证明除了上面列出的文件，其他文件的哈希都没变。

---

## 6. 和「开发」并行时怎么管代码、怎么避免部署冲突（回应补充要求④）

**首选：先建 git 仓库（需要用户拍板，因为现有规定是「不要提交 git」）**

1. 新建**私有**仓库，例如 `qiuli55/flux-cloud`。
2. 首个提交 = **线上 `/opt/flux-cloud` 的只读快照**（排除 venv、`__pycache__`、数据、`.env`，提交前做一次密钥扫描），而不是本机副本。这样仓库从一开始就和线上一致。
3. 把本机副本和快照的差异（例如 github/mcp 连接器，如果它们还没上线）拆成各自的分支或 PR，由各自的负责人认领。
4. 之后我和「开发」各开分支、各提 PR，按普通 merge commit 合并。再加一个最简单的 GitHub Actions（pytest），审查就有 SHA 可以对。
5. 部署只从 main 的某个 SHA 部署，部署记录里写明 SHA。

**在建仓之前的过渡办法（如果用户暂时不同意建仓）**

1. **各用各的副本，不改共享目录**：`/workspace/b-account-service` 当作只读的公共基线。我在 `/workspace/flux-cloud-ssh-vault/` 拷一份来开发；建议「开发」也用自己的副本，例如 `/workspace/flux-cloud-dev/`。
2. **基线清单**：开工前把基线的逐文件 sha256 存到 `PR-1A-baseline.sha256`。交付物是**统一 diff 补丁** `PR-1A.patch`，加上新清单和测试日志。审查就审这份补丁和清单，审查结论绑定在补丁的 sha256 上，相当于没有 git 时的「同一个 head」。
3. **共享文件只追加**：`main.py` 和 `models.py` 的追加位置都在文件末尾或 include 区末尾，双方的补丁按顺序 `patch` 就能合上。如果真的冲突，后提交的一方负责手工合并后重新跑全量测试，并重新送审。
4. **部署互斥**：
   - 同一时间只能有一方部署。部署前**先告诉产品**，由产品放行（产品就是那把「锁」），而且需要用户同意。
   - 部署时，先从线上 `/opt/flux-cloud` 只读拉一份快照，再按顺序打上「已经批准的补丁」，跑全量测试，然后部署。**绝不拿任何人的整个副本直接覆盖线上**，避免把对方没批准的改动带上去。
   - 每次部署都追加一条记录到 `/workspace/b-account-service-notes/DEPLOY-LOG.md`，内容包括时间（北京时间）、执行人、补丁 sha256、部署前后的文件清单哈希、线上数据库的备份文件名、health 检查结果。
   - 部署后通知产品和「开发」，大家以新的线上快照作为新基线。
5. 现在已知的漂移：本机副本里 `github_connectors.py`、`mcp_connectors.py`、`token_crypto.py`、`mcp_token_crypto.py`、`internal_auth.py` 等文件是 11-29/11-30 改的，它们是否已经上线我核实不了。所以 PR-1A 的**最终补丁会以线上快照为基线重新生成一次**。

---

## 7. 风险

| 风险 | 说明和应对 |
| --- | --- |
| 部署会短暂中断 | 单进程 uvicorn，重启大约 3–5 秒。这期间登录、续期、中转 WebSocket 都会断开，客户端会自动重连。进程内的限流和登录锁定计数会被清零，vault 的槽限流在数据库里，不受影响。建议挑凌晨低峰部署，并提前告诉产品 |
| 线上数据库变更 | 只是 `create_all` 新建 4 张空表，**不改老表**，可以重复执行。回滚方式：恢复旧代码然后重启；新表留着无害，或者经确认后再 `DROP` |
| 备份 | 部署前在 B 机用 `sqlite3 flux-cloud.db ".backup …/flux-cloud-<时间>.db"` 做一份在线一致备份（WAL 模式下安全），跑 `PRAGMA integrity_check`，再把 `/opt/flux-cloud` 代码打包（不含 venv）。部署前确认剩余空间大于 `FLUX_CLOUD_MIN_FREE_MB`（2 GiB） |
| 线上不是 SQLite | 部署前只读核实 `FLUX_CLOUD_DATABASE_URL` 有没有设置（只看这个变量是否存在，不输出值）。如果是 PostgreSQL，`create_all` 照样能用，级联删除也照常生效，但要另做一份 `pg_dump` 备份 |
| 代码漂移和并行冲突 | 见 §6。最坏的情况是把「开发」没批准的改动带上线，按 §6 的做法可以避免 |
| nginx | 推荐的 `/api/ssh-vault` 已经被 `location /` 覆盖，不需要改。如果选了 `/api/v1/...`，部署前要只读核实线上的 location |
| 账号服务被攻破 | 攻击者只能拿到密文（安全性靠 Argon2id 加密码强度，见原 §1.8）。但这台服务器也是登录权威，攻击者可以签发 token 去拉槽，所以槽的限流对他无效。这一点原方案已经说明过 |
| 共享签名密钥 | A 机 flux-server 也持有 `FLUX_CLOUD_SECRET_KEY`，理论上能签出 reauth token。这是现有的信任模型（它本来就能签 access token），不是新问题，需要安全审查知悉 |
| 没有 CI 和 SHA | 在建仓之前，审查只能对着补丁的 sha256 做，流程上比 flux 仓库弱。这是建议先建仓的主要理由 |

---

## 8. 待定问题

1. **账号服务的版本管理**：同意新建私有仓库 `qiuli55/flux-cloud`（以线上快照作为首个提交）吗？这和「不要提交 git」的现有规定冲突，**必须由用户拍板**。如果不同意，就按 §6 的补丁办法走。
2. **路由前缀**：账号服务用 `/api/ssh-vault`，Flux 本机仍对外提供 `/api/v1/ssh-vault`，这样可以吗？
3. **没有密码的账号怎么再验证**：OAuth 首登的账号也有系统生成的初始密码，但用户可能不知道。第一版提示「请先在账号页设置登录密码」可以吗？另一个办法是用邮箱验证码，但那要改 `email_codes.py` 的用途枚举，属于越界改动，不建议。
4. **数据导出要不要包含 SSH 库密文**：要包含就得改 `auth.py:_build_export`。第一版建议不含（密文脱离同步密码也没用），在账号页注明即可。是否同意？
5. **账号页「注销账号」的说明**要不要加上「SSH 库」？加的话要改 `web/account.*`。第一版建议不改，由于有级联删除，数据会照删不误。
6. **rotate 和 reset 的安全邮件通知**：默认开启（调用现有的发信函数）。是否同意？
7. **谁来部署、在什么时间部署**：按产品的要求，上 B 机部署前先告诉产品，并取得用户同意。执行人是我还是「验收」？
8. 两个开关列放进 PR-6 的迁移，PR-1B 不带迁移，这样可以吗？（这样能避免和「安装与卸载」以及 A–E 各 PR 抢 alembic head。）

---

*（完）本文件只是方案。没有改动 `/workspace/b-account-service` 的任何源码文件（只在本机跑过一次现有测试，测试数据写在已被忽略的 `.test-data/` 里），没有建仓库、没有提交、没有推送，也没有连接 B 机或任何生产主机。*

---

## 产品裁定（2026-12-02 01:23）

- 方案通过，拆成 1A 和 1B。照做：vault 接口只认 Bearer；Q6 改为「10 分钟内重新验证登录密码」，新增 /reauth；部署时以线上快照为基线打补丁。
- Q1 要不要建私有仓库，由产品去问用户。答复之前按「各自副本 + 基线清单 + 补丁」准备，不建仓库，不提交。
- Q2：账号服务用 `/api/ssh-vault/*`，本机对桌面端提供 `/api/v1/ssh-vault/*`。
- Q3：没有登录密码时提示「请先在账号页设置登录密码」，并给一个**跳转入口**。
- Q4：导出不包含 SSH 库密文，但**导出说明里要加一句「SSH 库不在导出范围内」**。这需要小改 auth.py 导出的说明文字，或者 web/account 页面。
- Q5：**注销说明要加一行「SSH 库会一并删除」**（要改 web/account.*），删除照常靠级联完成。
- Q6：rotate 和 reset 默认发中文安全邮件，邮件里不带任何密钥或恢复码。
- Q7：1A 由 @验收 部署到 B 机。部署前先告诉产品，产品去征求用户同意。
- Q8：开关列放在 PR-6，PR-1B 不带迁移。
- 顺序：#72 合入后再开 PR-1。

## 与开发对齐（01:26）
- 迁移登记表 ssh_vault_schema_migrations，编号 2000–2999（开发 app_schema_migrations 1000–1999，0001–0999 留给核心）。
- db.py 末尾追加一段包 init_db，不改现有行；main.py 末尾 include_router。
- 部署不得用仓库里的 deploy/nginx-flux-cloud.conf 覆盖线上 nginx（线上多 /mobile/ /bot/ /fluxbot-mobile/）。B 机磁盘已用 95%。
- 本机副本里没上线的改动（GitHub/MCP 连接器、internal_auth、token crypto，线上缺 cryptography）单独整理成一个 PR，不能夹带在 PR-1A 里。
