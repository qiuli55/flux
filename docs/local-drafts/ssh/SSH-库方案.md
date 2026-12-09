> **2026-12-02 01:33 更新（以此为准）**：服务端部分已改为放进 B 机账号服务（私有仓库 qiuli55/flux-cloud），不放 Flux 后端、不用 alembic。账号服务路由为 `/api/ssh-vault/*`，表名统一用 `ssh_vault_` 前缀（vaults/keyslots/entries/access_events），代码放在 `app/ssh_vault/`。迁移登记用 `ssh_vault_schema_migrations`，编号段 2000–2999；db.py 只在末尾追加一段包一层 init_db，main.py 末尾 include_router。Flux 本机后端只做中转 `/api/v1/ssh-vault/*`，不加迁移。细节见 `PR-1-账号服务方案.md`。下文中 Flux 后端 / alembic / `ssh_vault_vaults` 的写法已过时。

# 「SSH 库」方案设计（待产品确认，未写代码）

> 依据代码：`qiuli55/flux` 分支 `feat/workbench-browser-and-desktop-control` head `78bd7c2`（= main `a1b9fcd` + #70/#71，即将成为 main）。
> （旧版本这里记了 Flux Alembic head；SSH 库服务端不再用 Flux 迁移，此行作废。）
> 本方案只是设计：没有改代码、没有提交、没有开 PR。不发版、不部署。

---

## 0. 先说结论（给产品拍板用）

1. **后端只当「密文保险柜」**：加密和解密全部在客户端（Electron 主进程；Web 以后在浏览器里）完成。Python 后端从头到尾不接触明文，也不需要任何加密库（`backend/requirements.txt` 不用加依赖）。因此「数据库和接口里没有明文」靠结构保证，不靠「记得别打日志」。
2. **算法**：Argon2id（m=64 MiB，t=3，p=1）派生 KEK，XChaCha20-Poly1305 包裹 32 字节随机 DEK，条目也用 XChaCha20-Poly1305 加密。客户端只用一套 TypeScript 实现（`hash-wasm` + `@noble/ciphers`，均为 MIT），Electron 和浏览器跑的是同一份代码和同一组测试向量。
3. **桌面端 SSH**：Electron 主进程里用 `ssh2`（MIT，纯 JS），终端用工作台已有的 `@xterm/xterm`。**不用系统 OpenSSH，也不用 node-pty**，因为那样私钥会落进临时文件，Windows 上还要处理 ConPTY 和 ssh-agent。
4. **私钥只待在主进程**：渲染进程（工作台页面）和 Agent 都拿不到私钥和密码。选择密钥文件时由主进程直接读文件。粘贴进来的私钥只经过一次 IPC 传给主进程，然后立刻清空输入框。
5. **Agent 只拿句柄**：连接由桌面主进程持有，Agent 通过 MCP 工具传一个不透明句柄（`sshh_…`）让主进程代为执行。Agent 能**提议**新增或修改条目，但只能提交非敏感字段。每一次写入都要用户在确认卡上点确认，确认后才在本地加密入库。自动化任务里没人确认，就直接用中文失败。
6. **Web 建议第一版不做**，放到第二版。理由见 §5：今天 Web 根本连不到任何桌面端（`DesktopHostService` 是后端进程内的内存状态，Web 永远显示「需要电脑」），浏览器里也没有系统钥匙串，DEK 只能放在页面 JS 里，XSS 的风险面大很多。不过加密包从第一天起就按浏览器也能跑来写，Web 第二版不用重做加密。
7. **最大的未决问题：密文放在哪台服务器上。** 账号云在 B 机，不能改。「Flux 后端自己的表」需要一个**所有设备都连得到的 Flux 后端实例**来做权威存储，现成的候选是 A 机的 `deploy/flux-server.service`（端口 8801）。这涉及生产部署，必须由用户同意（§7 Q1）。在那之前只做开发和测试：本机再起一个后端实例当权威端。 **【已决 2026-12-02：放进 B 机账号服务，私有仓库 qiuli55/flux-cloud，见 PR-1-账号服务方案.md】**

---

## 1. 加密结构

### 1.1 密钥层级

```
同步密码 ──Argon2id(salt_pw, m=64MiB,t=3,p=1)──► 32B ──HKDF-SHA256(info="flux-sshv/1/kek/password")──► KEK_pw ─┐
恢复码(128 bit 随机) ──HKDF-SHA256(salt_rc, info="flux-sshv/1/kek/recovery")──────────────────────────► KEK_rc ─┤
                                                                                                                │ XChaCha20-Poly1305 包裹
                                                                                    DEK(32B 随机, 每个 key_epoch 一把) ◄┘
DEK ──XChaCha20-Poly1305(每条随机 24B nonce)──► 条目密文（名称/主机/用户名/私钥/口令/密码/known_hosts/标签/备注全在里面）
```

- **DEK**：建库时由 `crypto.getRandomValues` / Node `randomBytes` 生成。每次「彻底轮换」（见 §1.5）都会生成新的 DEK，同时 `key_epoch` 加 1。
- **keyslot**：每把 DEK 有两个包裹槽，分别是 `password` 和 `recovery`。服务端每个库对每种槽只存一份，只存当前 `key_epoch` 的版本。
- **恢复码**：128 位随机数，用 Crockford Base32 编码，加 1 个字符的校验位，分组显示成 `XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-X`（26+1 个字符）。熵已经够高，所以只用 HKDF（带 16 字节随机 salt），不走 Argon2id，换设备时解锁也快。**只在建库或重新生成时显示一次**，提供「复制」和「下载为 .txt」，用户必须勾选「我已妥善保存」才能继续。
- **不从 Flux 登录密码派生任何密钥材料**，这条由代码结构和单测保证：加密包的 API 根本不接收登录密码。

### 1.2 参数

| 项 | 取值 | 说明 |
| --- | --- | --- |
| KDF | Argon2id v1.3 | `hash-wasm`（MIT，WASM 实现）。Electron 主进程和浏览器用同一份；不依赖 Node 内置的 argon2，因为 Electron 45 自带的 Node 版本里不一定稳定 |
| m / t / p | 65536 KiB / 3 / 1 | 参照 RFC 9106 的第二推荐档。p=1 是因为浏览器的 WASM 没有线程，两端要保持一致。桌面端约 0.3–0.8 s，浏览器约 1–2 s，实现时实测后再微调 |
| 参数随槽存储 | `kdf_params` JSON | 以后提高强度时，用户下次解锁成功就静默按新参数重新包裹，旧客户端仍能读 |
| salt | 16 B 随机，每个槽独立 | 改密码时重新生成 |
| AEAD | XChaCha20-Poly1305 | `@noble/ciphers`（MIT，2024 年经 Cure53 审计）。24 B 随机 nonce 可以放心随机取，不需要计数器，也就不存在多设备并发写时 nonce 撞车的问题 |
| 备选 | AES-256-GCM | 如果安全审查坚持只用平台原生实现（WebCrypto / Node crypto），可以换成它：信封里的 `alg` 字节已经预留，nonce 改为 12 B 随机，单把 DEK 加密的消息数量远低于 2^32，安全余量足够。本方案默认用 XChaCha |

### 1.3 信封格式（版本化）

所有密文都用二进制信封，在 JSON 里以 base64url 传输：

```
magic   "FSV1"            4 B
version u8 = 1            1 B
alg     u8 (1=XChaCha20-Poly1305, 2=AES-256-GCM)
kind    u8 (1=entry, 2=keyslot-password, 3=keyslot-recovery, 4=manifest)
key_epoch u32 BE          4 B
nonce   24 B（alg=2 时为 12 B）
ciphertext || tag(16 B)
```

**AAD = 信封头（magic…nonce 全部字节） || 绑定串**，绑定串用 UTF-8 规范拼接：

- 条目：`flux-sshv/1|entry|{account_id}|{vault_id}|{entry_id}|{revision_base}`
- 槽：`flux-sshv/1|slot|{account_id}|{vault_id}|{kind}|{key_epoch}`

作用如下：

- 把 A 条目的密文换到 B 条目、换到别人的库，或换到另一个 epoch 下，解密都会失败，因为 AAD 不匹配。
- `revision_base` 是客户端写入时依据的版本号。服务端分配的新 revision 不进 AAD，因为客户端事先不知道它。防回滚见下一条。
- **防回滚和防隐藏**：客户端本地记录每个条目「见过的最高 revision」，服务端返回更低的 revision 就拒绝并给出中文告警。此外还维护一个加密的 **manifest**（kind=4，内容是 `{entry_id: revision}` 列表 + 计数），每次写入时更新。服务端如果偷偷少返回条目，客户端能察觉，并提示「服务器返回的数据不完整」。manifest 放在第一版做（工作量小），由安全审查决定是否保留。

**明文结构**（解密后的 JSON，键名固定）：

```json
{
  "v": 1,
  "name": "生产-web-01", "host": "10.0.0.5", "port": 22, "username": "deploy",
  "auth": { "kind": "key", "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----…", "passphrase": "…" }
       // 或 { "kind": "password", "password": "…" }
  "proxy_jump": ["<entry_id>", "..."],
  "known_hosts": [{ "alg": "ssh-ed25519", "sha256": "SHA256:…", "key": "AAAA…", "added_at": "…" }],
  "tags": ["生产"], "notes": "…",
  "agent_visible": true,
  "updated_at": "2026-12-02T00:00:00+08:00", "updated_device": "<device label>",
  "pad": "…"
}
```

- **填充**：明文补齐到 1 KiB 的整数倍，最少 1 KiB；大于 8 KiB 时补齐到 4 KiB 的整数倍。这样服务端从长度上看不出认证方式（是密码还是 RSA-4096 私钥）。
- **服务端没有任何可读元数据**：服务端只看得到 entry_id（随机 UUIDv4）、revision、是否已删除、密文长度（已填充）和时间。

### 1.4 首次建库和新设备解锁

**建库**（桌面端「SSH 库」页面 → 「开启 SSH 库」）：

1. 用户设置同步密码。强度要求见 §7 Q4，建议至少 12 位，并用 `zxcvbn-ts`（MIT）评分 ≥ 3。
2. **「不能等于登录密码」的校验**：同一个对话框里还要求输入**当前 Flux 登录密码**，文案是「仅用于确认两者不同，不会保存」。登录密码走现有的账号云登录接口验证（经本机后端 `flux/cloud/session.py` 的 `CloudClient.login`），验证通过后在**本机**做比较：完全相同、忽略大小写后相同、或一方包含另一方，都拒绝，并提示「同步密码不能和 Flux 登录密码相同或相近」。**同步密码本身绝不发给任何服务器**，账号云只看到它本来就知道的登录密码。局限：如果用户以后把登录密码改成和同步密码一样，我们发现不了，文档里会写明。
3. 客户端生成 vault_id、DEK 和恢复码，算出两个槽，然后 `POST /ssh-vault`。
4. 显示恢复码（只显示一次）。
5. 如果系统钥匙串可用，默认勾选「在本机记住解锁」（见 §1.6）。

**新设备**：登录同一账号 → 「SSH 库」页面显示「这个账号已有 SSH 库，输入同步密码或恢复码解锁」→ 拉取两个槽（受限流，见 §2.4）→ 在本地解开 DEK → 拉取全部条目。

**输错**：AEAD 校验失败就提示「同步密码不正确」或「恢复码不正确」。恢复码先在本地做校验位检查，打错字时直接提示「恢复码格式不对，请检查」，不算一次尝试。

### 1.5 修改同步密码、重新生成恢复码、彻底轮换

- 库里的数据量很小（几十条、每条约 1–4 KiB），所以**修改同步密码和重新生成恢复码默认都做「彻底轮换」**：生成新的 DEK，重新加密全部条目，`key_epoch` 加 1，重新生成两个槽（只改密码时恢复码保持不变，用新 DEK 重新包裹；只重新生成恢复码时，密码槽用同一个新 DEK 重新包裹，这需要用户再输一次当前同步密码）。然后**一次请求原子提交**：`POST /ssh-vault/rotate`，带 `expected_key_epoch`，版本不符返回 409。
- 这样「旧密码失效」才是真的失效：一个以前偷到旧槽、又知道旧密码的人，最多只能解开**旧 DEK**，而服务端上已经没有用旧 DEK 加密的数据了。如果只重新包裹 DEK 而不换 DEK，他照样能解开以后写入的新数据。
- 其他设备下次同步时发现 `key_epoch` 变了，就作废本机缓存的 DEK（包括钥匙串里的），提示「SSH 库的同步密码已在其他设备上修改，请重新解锁」。
- 诚实的局限：轮换之前已经被下载到本地的旧明文（比如攻击者当时已经控制了某台设备），轮换管不到。
- **都忘了**：页面上用中文说明「同步密码和恢复码都忘记时无法恢复，只能清空重建」→ `POST /ssh-vault/reset`，需要输入「清空重建」四个字，并且要求最近重新登录过（§7 Q6）→ 服务端删除这个账号的库、全部条目和槽。没有任何服务端后门。

### 1.6 本机钥匙串

- 用 **Electron `safeStorage`**：Windows 走 DPAPI，macOS 走 Keychain，Linux 走 libsecret / kwallet。不用 `keytar`（已归档，而且是原生模块）。
- 只有当 `safeStorage.isEncryptionAvailable()` 为真，**并且**在 Linux 上 `getSelectedStorageBackend()` 不是 `"basic_text"` 时，才算「有钥匙串」。`basic_text` 实际上是写死的明文密钥，必须当作没有钥匙串。
- 存储位置：`~/.flux/ssh-vault/<account_id>/device-key.bin` = `safeStorage.encryptString(base64(DEK) + key_epoch)`，文件权限 0600。没有钥匙串时**不写这个文件**，每次启动都要求输入同步密码。
- 本机密文缓存：`~/.flux/ssh-vault/<account_id>/cache.json`，只存信封、revision、manifest 和本机「见过的最高 revision」。离线时可以用它打开库。
- 「锁定库」：主进程把 DEK 和全部已解密条目的 `Uint8Array` 用 `fill(0)` 清零，删除 `device-key.bin`。锁定之后已经打开的 SSH 会话怎么处理，见 §7 Q3。另外支持**空闲自动锁定**（建议默认 30 分钟，可以设置）和**系统锁屏或休眠时锁定**（`powerMonitor` 的 `lock-screen` / `suspend` 事件）。
- 「桌面端安装与卸载」PR 里的「同时删除 Flux 本地数据」会覆盖 `~/.flux/ssh-vault/`。卸载时还要顺带清掉 safeStorage 在钥匙串里的条目（Windows 的 DPAPI 没有单独条目，删掉文件就够了），需要和那个 PR 协调。

### 1.7 内存卫生（JS 环境下能做到什么）

- DEK、私钥、口令在主进程里一律用 `Uint8Array` 保存，用完立刻 `fill(0)`。只在交给 `ssh2` 时才转成 Buffer，交完立刻清零。
- 同步密码从渲染进程经 IPC 传过来时是字符串，无法可靠清零。我们能做的是缩短它的生命周期：立即派生、丢掉引用，渲染进程的输入框也立即清空。这是 JS 的固有局限，会在文档里写明。
- 主进程**不打印**任何 vault 相关的值。`ssh2` 的 `debug` 回调永远不挂。`BackendHost` 收集的后端日志（`apps/desktop/src/backend.ts` 里的 `state.logs`）本来就不会经过这些数据。
- 渲染进程**只能拿到非敏感字段**：名称、主机、端口、用户名、标签、备注、指纹、公钥。私钥、口令和密码对渲染进程是**只写**的，只能「替换」，不能「查看」。编辑表单里显示为「已保存（SHA256:… 指纹）」。

### 1.8 威胁模型和明确的局限

| 威胁 | 能否防住 | 说明 |
| --- | --- | --- |
| 服务器或运营方读数据库、看接口流量、看日志 | ✅ | 服务端只有密文、salt、KDF 参数和版本号 |
| 数据库被拖库后离线暴力破解同步密码 | ⚠️ 只能拖慢 | **服务端限流挡不住离线暴力**，唯一的防线是 Argon2id 的成本加上密码强度。所以必须有强度门槛；恢复码有 128 位熵，不可能被暴力破解 |
| 拿到账号令牌的人在线拉取槽 | ⚠️ 限流 | 每个账号、每台设备限制拉取槽的频率，并通知其他设备（§2.4）。但只要拉到一次，之后就是离线破解 |
| 服务端替换、回滚、隐藏密文 | ✅（替换、回滚）/ ⚠️（隐藏） | AAD 绑定加 revision 单调检查加 manifest。服务端可以拒绝服务（比如删数据），这一点无法防止 |
| 本机被同一用户身份下的恶意程序控制 | ❌ | DPAPI、Keychain、Secret Service 都防不住同一用户身份的进程，已解锁的库就是可读的。可以缓解：自动锁定，以及不开启「在本机记住解锁」 |
| 工作台页面 XSS | ⚠️ | 渲染进程拿不到私钥和密码，但能看到主机、用户名和备注，也能发起「连接」。缓解：IPC 用 `trusted(event)` 校验来源（`apps/desktop/src/main.ts:118`）；连接和写入都要求用户主动操作 |
| **Agent 上下文泄露给模型供应商** | ⚠️ **需要产品知情** | `ssh_library.list` 和连接句柄会把**解密后的非敏感字段**（名称、主机、端口、用户名、ProxyJump、标签，可选备注）放进 Agent 上下文，也就**发给了模型供应商**（DeepSeek、OpenAI、Anthropic…），会话记录里也会有。私钥和密码永远不会。缓解见 §4.6 |
| 远端服务器被入侵 | ❌ | 超出范围。不转发 agent，也不开端口转发 |
| 元数据 | ⚠️ | 服务端看得到条目数量、大致大小、修改时间、来自哪台设备（不透明 id）、访问频率 |

---

## 2. 后端：表结构、接口、限流、日志

### 2.1 角色：同一套代码，两种模式

- **权威端**：B 机账号服务（qiuli55/flux-cloud），代码在 `app/ssh_vault/`，路由 `/api/ssh-vault/*`，只认 Bearer access token，敏感操作要先调 `/reauth` 拿 10 分钟 JWT。表由 db.py 末尾追加的 init_db 段创建，迁移登记 `ssh_vault_schema_migrations`，编号 2000–2999。
- **本机端**（桌面版本地后端）：`/api/v1/ssh-vault/*` 只做中转，转发到账号服务 `/api/ssh-vault/*`，带 `X-Flux-Vault-Relay` 中转密钥（`FLUX_SSH_VAULT_RELAY_KEY`）和本机账号云会话；Flux 后端不建表、不加迁移。
- 鉴权：账号服务直接用自己签发的 access token（`sub` = users.id）确定账号；`FLUX_AUTH_TOKEN` 和回环例外不能访问 vault 接口。

### 2.2 表结构（新增迁移 `<rev>_add_ssh_vault.py`，down_revision = 合入时的 head，现在是 `b2d4f6a8c0e1`）

新模型文件：账号服务 `app/ssh_vault/models.py`（表名前缀 `ssh_vault_`）。

**`ssh_vault_vaults`**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | Uuid PK | = vault_id，由客户端生成 |
| account_id | String(64) unique index | 账号云的用户 id |
| format_version | Integer | 1 |
| key_epoch | Integer | 每次轮换加 1 |
| seq | BigInteger | 库级单调计数，每次写入加 1，作为增量同步的游标 |
| manifest | LargeBinary nullable | 加密的 manifest 信封 |
| created_at / updated_at | DateTime(tz) | TimestampMixin |

**`ssh_vault_keyslots`**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | Uuid PK | |
| vault_id | Uuid FK → ssh_vault_vaults.id ON DELETE CASCADE | |
| kind | String(16) | `password` / `recovery`；唯一约束 (vault_id, kind) |
| key_epoch | Integer | |
| kdf | String(32) | `argon2id-v13` / `hkdf-sha256` |
| kdf_params | JSON | `{m,t,p,len}` |
| salt | LargeBinary(16) | |
| envelope | LargeBinary | 包裹后的 DEK 信封 |
| created_at | DateTime(tz) | |

**`ssh_vault_entries`**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | Uuid PK | = entry_id，由客户端生成 |
| vault_id | Uuid FK CASCADE, index | |
| revision | BigInteger | 写入时等于 `ssh_vault_vaults.seq` 的新值；index (vault_id, revision) |
| key_epoch | Integer | |
| deleted | Boolean | 删除记录（墓碑），永久保留，体积很小 |
| envelope | LargeBinary nullable | 墓碑为 NULL；单条上限 64 KiB |
| updated_device | String(64) | 不透明的设备 id（来自请求头 `X-Flux-Device-Id`，桌面端首次启动时随机生成） |
| created_at / updated_at | DateTime(tz) | |

**`ssh_vault_access_events`**（限流和审计，不放任何秘密）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | Uuid PK | |
| account_id | String(64) index | |
| device_id | String(64) | |
| ip_hash | String(64) | 对 `X-Forwarded-For` 做带盐 HMAC，不存原始 IP |
| kind | String(24) | `slot_fetch` / `unlock_fail` / `unlock_ok` / `reset` / `rotate` |
| created_at | DateTime(tz) index | 保留 30 天 |

同一个迁移里还要给 `agent_capabilities` 表加**两列**：`ssh_connect`（Boolean，默认 false，对应 §4 的「连接 SSH 服务器」开关）和 `manage_ssh_library`（Boolean，默认 false，对应 §4A 的「管理 SSH 库」开关）。这两列的定义写在 `backend/flux/models/agent_capability.py`。

额外上限：每个库最多 500 条，每个请求体最大 2 MiB，超出时返回中文 413/422。

### 2.3 接口（账号服务前缀 `/api/ssh-vault`，代码在 `app/ssh_vault/router.py`；Flux 本机中转前缀 `/api/v1/ssh-vault`，只转发。下面的端点名按账号服务路径理解，细节以 PR-1-账号服务方案.md 为准）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/ssh-vault` | `{exists, vault_id, format_version, key_epoch, seq, entry_count}` |
| POST | `/ssh-vault` | 建库 `{vault_id, key_epoch:1, keyslots:[…], manifest}`；已存在时返回 409 |
| GET | `/ssh-vault/keyslots` | 返回两个槽。**受限流**；每次调用记一条 `slot_fetch` |
| POST | `/ssh-vault/unlock-events` | `{ok: bool, via: "password"\|"recovery"}`。客户端自愿上报，用于计数和通知其他设备；**诚实说明：它只防得住老实的客户端** |
| GET | `/ssh-vault/entries?since=<seq>&limit=200` | 增量拉取（包括墓碑），返回 `{entries:[{id,revision,key_epoch,deleted,envelope}], next_since, seq, key_epoch}`。`since=0` 表示全量 |
| PUT | `/ssh-vault/entries/{id}` | `{base_revision, key_epoch, envelope, manifest}`。`base_revision` 与服务端当前值相同（新建时为 0）就写入并返回新 revision；不同就返回 **409 `ssh_vault_conflict`**，附带服务端当前的信封。`key_epoch` 不等于当前值时返回 409 `ssh_vault_epoch_changed` |
| DELETE | `/ssh-vault/entries/{id}?base_revision=` | 写墓碑；版本不符返回 409 |
| POST | `/ssh-vault/entries:batch` | 导入时批量写入，单个事务，逐条做 base_revision 检查 |
| POST | `/ssh-vault/rotate` | `{expected_key_epoch, new_key_epoch, keyslots, entries:[{id, envelope}], manifest}`。**必须覆盖全部未删除的条目**，否则返回 422。单个事务 |
| POST | `/ssh-vault/reset` | `{confirm:"清空重建"}` 加上「最近重新登录过」的检查，删除整个库 |

所有响应都**不含**任何明文。返回的 `envelope` 本身就是密文。OpenAPI 契约照例导出（后端 CI 有契约检查）。

### 2.4 限流（能做到的和做不到的）

- `GET /keyslots`：同一账号每小时 10 次、每天 30 次；同一 `device_id` 每小时 5 次。超出返回 429，中文提示「解锁尝试过于频繁，请 N 分钟后再试」。正常设备拉一次就会缓存在本地，不会碰到上限。
- 客户端本地限制尝试次数（即使槽已经缓存，也必须经过这一关）：连续输错 5 次后锁 30 秒，之后每次翻倍，最多 15 分钟。计数存在 `~/.flux/ssh-vault/<account>/attempts.json`。
- `unlock_fail` 累计到阈值时，其他在线设备的「SSH 库」页面显示提醒：「有设备在 HH:MM（北京时间）多次输错同步密码」。
- **诚实说明**：拿到槽密文的人（运营方、拖库者、或者已经拉到过一次槽的人）可以离线无限次尝试，上面这些限流管不到。真正的保护是 Argon2id 的成本加上密码强度。如果以后需要服务端帮忙加固（OPRF / OPAQUE 那一类协议），那是第二阶段的事，而且对「运营方本人」照样无效。

### 2.5 日志脱敏

- vault 路由**从不**记录请求体或响应体，只打 `ssh_vault.put account=<hash> entry=<id> rev=<n> size=<bytes>` 这类日志。`uvicorn.access` 已经在 WARNING 级别（`flux/logging.py`）。
- 本机端转发用的 `httpx` 不开 debug，出错时只记状态码。
- 上一轮的运行日志会上传到账号云（`flux/cloud/uploader.py`），所以日志里连密文都不留。
- 测试：**金丝雀测试**。在测试里放入固定的「假私钥、假密码、假主机」明文，走完整流程后扫描 SQLite 文件、全部接口响应、`caplog` 和 `~/.flux` 测试目录，断言找不到这些明文。

---

## 3. 桌面端：SSH 客户端和终端

### 3.1 选型

| 组件 | 选择 | 许可 | 理由 |
| --- | --- | --- | --- |
| SSH 协议 | **`ssh2`**（Electron 主进程） | MIT | 纯 JS，支持 ed25519、RSA、ECDSA，支持 `hostVerifier` 异步回调、`forwardOut`（用于 ProxyJump）和 shell/exec 通道。私钥以 Buffer 形式传入，**不落盘** |
| 终端渲染 | `@xterm/xterm` + `@xterm/addon-fit` | MIT | `apps/web-dashboard/package.json` 里已经有，复用 `components/terminal/TerminalWindow.tsx` 的样式（纸白石墨） |
| 本地 PTY | **不需要** | — | 远端的 PTY 由 ssh2 的 shell 通道（`pty: {cols, rows}` 和 `setWindow`）提供，不需要 node-pty |
| 解析 ssh_config | `ssh-config`（npm） | MIT | 或者自己写一个小解析器，只支持 Host/HostName/Port/User/IdentityFile/ProxyJump/Include |
| 生成和解析密钥 | `ssh2` 的 `utils.generateKeyPairSync('ed25519')` 和 `utils.parseKey` | MIT | 直接输出 OpenSSH 格式；公钥一行可以直接复制 |
| 加密 | `hash-wasm`、`@noble/ciphers`、`@noble/hashes`（HKDF） | MIT | 见 §1.2 |

**放弃系统 OpenSSH 加临时 ssh-agent 的理由**：私钥要么落进临时文件（违反「不得明文落盘」），要么得在每个平台上起私有 agent（Windows 的 ssh-agent 是系统服务加命名管道，没法单独开一个私有实例）；密码认证要靠 `SSH_ASKPASS` 绕过去；交互终端需要 node-pty（原生模块，Windows 上还要处理 ConPTY）；Windows 机器上也不一定装了 OpenSSH 客户端。

### 3.2 打包影响

- `apps/desktop/package.json` 现在**没有任何运行时依赖**（只有 devDependencies），需要新增 `dependencies`，由 electron-builder 打进 asar。预计增加约 1–2 MB。
- `ssh2` 有两个**可选**原生依赖：`cpu-features` 和自带的 crypto binding（加速 chacha20 和 AES-GCM）。方案是**不编译它们**：设置 `npmRebuild: false`，并在 `.github/workflows/desktop-electron.yml` 里用 `npm ci --omit=optional`。这样功能不受影响（ssh2 会退回到 Node crypto 和 JS 实现），代价是少一点加速。**这一点要在 Windows 和 Linux 的官方 CI 上实测确认**，不能凭推断就写成已通过。
- 这会动到 `apps/desktop/electron-builder.yml`、`package.json` 和 workflow，与「桌面端安装与卸载」PR 冲突的可能性很高。我建议安装卸载 PR 先合，SSH 相关的打包改动后合，冲突一旦出现就先报产品。

### 3.3 连接流程（主进程模块 `apps/desktop/src/sshVault/`）

```
sshVault/crypto.ts     ← 来自共享包 packages/vault-crypto（§6）
sshVault/store.ts      解锁/锁定、钥匙串、cache.json、冲突处理
sshVault/sync.ts       经本机后端 /api/v1/ssh-vault/* 同步（X-Flux-Device-Id）
sshVault/ssh.ts        ssh2 连接池、ProxyJump 链、hostVerifier、会话表
sshVault/keys.ts       私钥文件选择、粘贴校验、生成（§3.6）
sshVault/importers.ts  ~/.ssh/config、私钥文件、known_hosts 导入
sshVault/ipc.ts        ipcMain.handle("ssh-vault:*")，全部先过 trusted(event)
sshVault/agent.ts      Agent 句柄、授权、写入提议（§4、§4A）
```

- `preload.cts` 新增 `fluxDesktop.sshVault` 命名空间：`status / setup / unlock / lock / list / get(非敏感) / save / remove / importConfig / pickKeyFile / pasteKey / generateKey / copyPublicKey / openTerminal / write / resize / close / onData / onHostKeyPrompt / onProposal`。**不存在任何返回私钥或密码的方法**。
- **ProxyJump**：每一跳都引用库里的另一个条目（导入 `~/.ssh/config` 时把 `ProxyJump name` 解析成对应条目）。连接时依次建立 `Client(jump1)` → `forwardOut(host2, port2)` → 把这条流作为 `sock` 交给 `Client(target)`。最多 3 跳，并检测循环引用。每一跳都单独做主机指纹校验。第一版**不支持**在 ProxyJump 里写一个库外的 `user@host`，发现时提示「请先把跳板机加入 SSH 库」。
- 关闭 agent forwarding 和 X11 转发；keepalive 设为 30 秒。
- 终端：渲染进程开一个 xterm 窗口（沿用 `terminalWindow.ts` 的打开方式），数据经 `ssh-vault:terminal-data` 和 `ssh-vault:terminal-input` 传输，标题显示「名称 · user@host」。断线后显示中文提示和「重新连接」按钮。

### 3.4 known_hosts 和主机指纹

- 每个条目里加密保存 `known_hosts` 数组（随库同步），一台机器在一台设备上信任之后，换设备也认。
- `hostVerifier(key, cb)` 计算 `SHA256:` 指纹：
  - **首次连接**：弹出中文确认框「首次连接 生产-web-01（10.0.0.5:22）。主机指纹 ED25519 SHA256:…，请与服务器管理员核对后再信任。」按钮是 [信任并连接] / [取消]，默认焦点在「取消」。
  - **指纹变了**：显示红色警告「主机指纹与之前保存的不一致，可能是服务器重装，也可能遭到中间人攻击。」，并列出新旧指纹。默认**拒绝**，用户要勾选「我已确认」才会出现 [更新指纹并连接]。
  - 匹配：直接连接。
- 导入：可以选择导入 `~/.ssh/known_hosts` 中与条目匹配的行，支持 `|1|` 哈希主机名的 HMAC-SHA1 匹配。

### 3.5 「资源与管理」→「SSH 库」入口

- `apps/web-dashboard/src/shell/nav.ts`：在「资源与管理」组里插入 `{ id: "ssh", label: "SSH 库", icon: "server" }`（建议放在「文件库」之后），同时更新 `app/router.ts` 的 `View`、`VIEW_LABEL` 和 `VIEW_GROUP`，以及 `shell/nav.test.ts` 里的顺序断言。
- 页面：`pages/SshVaultPage.tsx` 加上 `components/ssh/*`（列表、编辑器、导入向导、建库和解锁、恢复码、修改密码、冲突提示、Agent 写入确认卡）。
- Web 第一版只显示说明：「SSH 库目前只能在电脑上的 Flux 桌面端使用。」（理由见 §5）

### 3.6 私钥输入：选择文件和粘贴（新增需求）

两种方式在编辑器和 Agent 写入确认卡（§4A）里**都提供**，效果完全一样：

**A. 选择私钥文件**

- 按钮「选择私钥文件…」→ 主进程 `dialog.showOpenDialog`，默认目录是 `~/.ssh`。过滤器为「私钥文件（*.pem、*.key、无扩展名）」，并允许「所有文件」（因为 `id_ed25519`、`id_rsa`、`id_ecdsa` 这类文件没有扩展名）。
- **由主进程直接读取文件内容**，内容不经过渲染进程。读取上限 16 KiB，超过就提示「文件太大，不像私钥文件」。
- 用户选了 `.pub` 文件，或者文件内容以 `ssh-ed25519 ` / `ssh-rsa ` / `ecdsa-sha2-` 开头时，提示「这是公钥文件，请选择对应的私钥（通常是不带 .pub 的同名文件）」。

**B. 粘贴私钥**

- 多行输入框「粘贴私钥内容」，输入时字符可见，便于检查（与 1Password 的做法一致）。点「使用这个私钥」时，内容**经一次 IPC 交给主进程**，渲染进程随即清空输入框并丢弃这个字符串，以后再也拿不回来。
- 主进程统一做规范化：去掉 BOM，`\r\n` 转成 `\n`，去掉首尾空白。

**校验（主进程，两种方式共用 `sshVault/keys.ts` 的 `validatePrivateKey(buf, passphrase?)`）**

| 识别结果 | 处理 |
| --- | --- |
| `-----BEGIN OPENSSH PRIVATE KEY-----`（新格式，ed25519/RSA/ECDSA） | `ssh2.utils.parseKey` 解析 |
| `-----BEGIN RSA PRIVATE KEY-----` / `EC PRIVATE KEY` / `PRIVATE KEY`（PKCS#1 / SEC1 / PKCS#8 PEM） | 解析；`Proc-Type: 4,ENCRYPTED` 或 `ENCRYPTED PRIVATE KEY` 视为带口令 |
| 带口令，但没有提供口令 | 弹出「这个私钥有口令保护，请输入口令」，用户输入后再次解析；口令错误提示「私钥口令不正确」，可以重试 |
| `PuTTY-User-Key-File-2/3:`（PPK） | 提示「暂不支持 PuTTY 的 .ppk 格式。请在 PuTTYgen 中打开它，选择「Conversions → Export OpenSSH key」导出为 OpenSSH 格式后再导入。」 |
| 公钥 / 证书（`-cert.pub`） | 「这是公钥（或证书），请提供私钥」 |
| 其他任何内容 | 「无法识别的私钥格式。支持 OpenSSH 格式（id_ed25519、id_rsa 等）和 PEM 格式（.pem）。」 |
| 解析成功 | 显示「ED25519 · SHA256:… · 注释」，并派生出公钥（可以复制）；**原始私钥文本和口令**加密写入条目的 `auth` |

「记住口令」是可选的：勾选后口令也加密存入库（需求原话「私钥及可选口令」）；不勾选的话，每次连接时主进程都弹窗询问口令，不保存。

- 校验失败**不会**把私钥内容写进任何日志或错误详情。错误对象只带「格式类别」这一个枚举值。
- 「连接成功」的验收要求两种输入方式都要真的连上测试 sshd（§8）。

---

## 4. Agent 连接服务器（使用条目，不涉及写入）

### 4.1 开关

- 在 `backend/flux/core/agent_capabilities/service.py` 的 `AGENT_CAPABILITY_FIELDS` 和 `AGENT_CAPABILITY_DEFAULTS` 里新增 `ssh_connect`，中文名「连接 SSH 服务器」，**默认关**。
- 设置页 `apps/web-dashboard/src/components/agent/ExecAgentSettings.tsx` 里加一行开关。遵循同一条规则：**打开后下次对话生效**（会话启动时由 `snapshot_for()` 取快照），**关闭立即生效**（`_teardown_disabled` 会断开该 Agent 的 SSH 句柄）。
- 新增 `ensure_ssh_connect_allowed(snapshot)`。开关没开时拒绝，提示：「当前执行 Agent 未开启「连接 SSH 服务器」。请在设置 → 执行 Agent 中打开该开关（下次对话生效）。」
- 是否要和 §4A 的「管理 SSH 库」合并成一个开关，见 §7 Q7。

### 4.2 用户选定条目，Agent 拿到句柄

1. 用户在任务执行的输入框旁点「服务器」→ 从 SSH 库里选一个或多个条目（只有已解锁时才能选）。也可以由 Agent 调用 `ssh.request_access(reason)` 弹出选择卡，让用户来选。
2. 主进程为每个选中的条目生成 `sshh_<随机 128 位>` 句柄，记录 `{session_key, entry_id, 过期时间=任务结束或 8 小时}`，并通过本机后端的内存表（扩展 `DesktopHostService`）告诉后端这个会话获得了哪些句柄。
3. Agent 看到的只有：`handle`、`name`、`user@host:port`（是否暴露主机和用户名见 §7 Q2）。

### 4.3 MCP 工具（新文件 `backend/flux/core/mcp/tools/ssh_tools.py`，参照 `capability_tools.py` 和 `terminal_tools.py`）

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `ssh.list_granted` | — | 本会话已获授权的句柄（非敏感字段） |
| `ssh.request_access` | `reason` | 弹出选择卡；自动化任务里直接用中文失败 |
| `ssh.exec` | `handle, command, timeout_s≤600` | 通过 `desktop_hosts.dispatch("ssh.exec", …)` 让主进程用 exec 通道执行。返回 `{exit_code, stdout_tail, stderr_tail, truncated}` |

- 命令风险分级复用 `flux/core/permissions/risk.py` 的 `classify_command` 和 `task_engine/approvals.py` 的审批卡（标题加上「远程：名称」）。自动化任务走同一个门槛（`automation_approval_unavailable`），直接用中文失败。
- 执行过程在用户界面上以一个「远程 Agent 终端」会话展示，用户可以随时停止（参照 Agent Terminal 的做法）。
- 桌面不在线：「需要电脑」（`DESKTOP_OFFLINE_MESSAGE` 的 SSH 版）。库已锁定：「SSH 库已锁定：请先在桌面端解锁 SSH 库」。主机指纹未确认：桌面端弹出 §3.4 的确认框，Agent 等待（等用户确认的这段时间不计入工具超时），用户拒绝就返回中文失败。
- 第一版不做：sudo 密码代填、SFTP、端口转发。

### 4.4 秘密不进上下文

- 工具参数里只有句柄，不会有秘密。
- 主进程返回输出之前，先用**字面量擦除**处理：把这个条目以及跳板机的密码、口令、私钥正文（逐行匹配，覆盖 base64 片段）替换成 `[已隐藏]`。
- 然后走现有的入站脱敏契约（`flux/core/context/redact.py`：`redact()` → CAS → step），与 `terminal.execute` 一致。
- 后端 `desktop_host` 的 debug 日志只记 kind 和 id，不记 payload（现状就是这样，`service.py:dispatch`）。

---

## 4A. Agent 管理 SSH 库（新增需求：`ssh_library.*`）

### 4A.1 开关「管理 SSH 库」

- 在 `backend/flux/core/agent_capabilities/service.py` 里新增字段 `manage_ssh_library`：加入 `AGENT_CAPABILITY_FIELDS`，`AGENT_CAPABILITY_DEFAULTS` 设为 `False`。对应的列在 `backend/flux/models/agent_capability.py`，迁移见 §2.2。
- 设置页 `ExecAgentSettings.tsx` 加一行「管理 SSH 库」，说明文字：「允许 Agent 提议新增或修改 SSH 库条目（每次都需要你确认；Agent 看不到也不能提交私钥和密码；不能删除）。」
- **生效规则与 #70 的开关完全一致**：打开后下次对话生效（会话启动时由 `AgentCapabilityService.snapshot_for()` 取快照，工具每次调用都按快照检查，参照 `capability_tools.py` 的 `_current_capability` 和 `_enforce_*`）；关闭立即生效（在 `_teardown_disabled()` 里撤销该 Agent 所有待确认的提议，卡片显示「已撤销：开关已关闭」）。有进行中的会话时，沿用现有的提示文案。
- 新增 `ensure_ssh_library_allowed(snapshot)`，参照 `ensure_automation_creation_allowed`，抛出 `PermissionDeniedError`：
  「当前执行 Agent 未开启「管理 SSH 库」，不能新增或修改 SSH 库条目。请在设置 → 执行 Agent 中打开该开关（下次对话生效），或自己在「资源与管理 → SSH 库」中操作。」`code="manage_ssh_library_disabled"`。

### 4A.2 工具（`backend/flux/core/mcp/tools/ssh_library_tools.py`）

| 工具 | 参数（只允许下列键，其余一律被 `reject_unknown` 拒绝） | 返回 |
| --- | --- | --- |
| `ssh_library.list` | `query?`、`tag?` | 条目列表：`{id, name, host, port, username, proxy_jump:[name], tags, has_credential: bool, auth_kind: "key"\|"password"\|"none", host_trusted: bool}`。**没有私钥、口令、密码，也没有指纹原文。备注默认不返回**（§4A.5） |
| `ssh_library.propose_add` | `name, host, port?, username, proxy_jump?:[entry_id\|name], tags?, notes?, generate_key?: bool, reason` | 等用户确认后返回 `{status:"saved", id, public_key?}`；被拒绝返回 `{status:"rejected"}`；超时返回 `{status:"expired"}` |
| `ssh_library.propose_update` | `id`，以及上面那些字段中要修改的子集，`generate_key?`、`reason` | 同上；确认卡里显示**修改前和修改后**的对比 |
| `ssh_library.generate_key` | `id, comment?, reason` | 为已有条目生成并替换 ed25519 密钥（也要确认）；只返回 `public_key` |

**没有删除工具。** 第一版 Agent 没有删除权限；`propose_update` 也不能把认证方式改成「无」。

### 4A.3 参数中的秘密检测（服务端和主进程各查一次，任一命中就拒绝）

拒绝时的提示：「不能通过 Agent 提交私钥或密码。请在确认卡中由你本人粘贴或选择私钥文件。」`code="ssh_secret_in_agent_args"`，并且**错误详情里不回显命中的内容**。

检查规则：

- 参数键：只允许白名单里的键。`password`、`passphrase`、`private_key`、`key`、`secret`、`identity_file`、`token` 这类键都会被 `reject_unknown` 挡掉；为了让 Agent 明白原因，这些键给出上面这条专门的提示。
- 值（所有字符串字段，**包括 notes 和 name**）：
  - 出现 `-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----`、`BEGIN OPENSSH PRIVATE KEY`、`PuTTY-User-Key-File-`、`Proc-Type: 4,ENCRYPTED`；
  - 出现 openssh-key-v1 的 base64 前缀 `b3BlbnNzaC1rZXktdjE`；
  - host 形如 `user:pass@host` 或 URL 里带密码；
  - 出现 `password=`、`passwd:`、`密码[:：=]` 后面紧跟非空值；
  - 现有 `redact()` 的高熵检测（熵阈值 4.5，长度 ≥ 20）命中。
- 合法性：`port` 必须是 1–65535；`host` 只接受主机名、IPv4 或 `[IPv6]`；`username` 只接受 POSIX 用户名字符；`proxy_jump` 必须引用已存在的条目；字段长度上限为 name 64、notes 2000、tags 20 个。
- 检测发生在提议入队**之前**，所以命中的参数不会进入卡片，也不会进入后端内存。不过 Agent 的工具调用参数本身已经在 Agent 自己那一侧的上下文和会话记录里了（L3 由 Agent 私有，Flux 存的 run step 会经过 `redact()`），这一点见 §4A.6。

### 4A.4 确认卡流程（必须由用户确认）

1. 工具调用 → `ensure_ssh_library_allowed` → 秘密检测 → **自动化任务检查**：任务来源是 `TaskOrigin.AUTOMATION` 时直接失败，提示「自动化任务不会等待人工确认：新增或修改 SSH 库条目需要你本人确认，已失败。」（与 `task_engine/approvals.py:raise_approval` 的 `automation_approval_unavailable` 走同一个门槛，新增审批类型 `ssh_vault_write`）。
2. 桌面在线检查（不在线就提示「需要电脑」）→ 后端把提议**只放在内存里**（`DesktopHostService` 旁边新建 `SshProposalStore`，10 分钟过期，不写数据库，因为里面有明文主机和用户名），然后 dispatch `ssh_library.propose` 给桌面主进程。会话里出现一条卡片消息，文字只写「Agent 请求新增 SSH 条目「名称」」。
3. 桌面端「SSH 库确认卡」（`components/ssh/ProposalCard.tsx`，在对话流和 SSH 库页面里都显示）：
   - 库已锁定：卡片上显示「请先解锁 SSH 库」和解锁入口，解锁后卡片继续。
   - 显示 Agent 提交的字段，用户可以逐项修改。更新类的卡片显示修改前后的对比。
   - **凭据区（只有用户能操作）**：「选择私钥文件…」/「粘贴私钥」/「使用密码」/「生成 ed25519 密钥」（`generate_key=true` 时默认选中这一项）/「暂不设置」。规则与 §3.6 完全一样，内容只进主进程。
   - 按钮：[确认保存] / [拒绝]。
4. 用户点「确认保存」后，**主进程在本地加密**，写入本机缓存，同步 `PUT /ssh-vault/entries/{id}`，然后回报后端 `{status:"saved", id, public_key?}`。工具这时才返回。
5. 用户拒绝、超时、开关被关闭、或者会话结束：提议丢弃，**什么都不会保存**，工具返回对应的状态并附中文说明。
6. **Web**：确认卡是同一个组件。但 Web 第一版没有库（§5），所以 Web 上显示「请先解锁 SSH 库：SSH 库目前只能在电脑上的 Flux 桌面端解锁和确认」。另外，今天 Web 连不到桌面端本机后端里跑的会话，所以 Web 能不能看到这张卡，取决于 §5 的中继。Web 第二版上线后，卡片可以在 Web 上解锁并确认（在浏览器本地加密）。这一点见 §7 Q8。

### 4A.5 生成密钥给 Agent 用

- `generate_key=true` 或者调用 `ssh_library.generate_key` 时：用户确认后，主进程用 `ssh2.utils.generateKeyPairSync('ed25519', {comment:"flux-<名称>"})` 生成密钥对。**私钥直接加密入库**，不经过渲染进程，也不经过 Agent。返回给 Agent 的只有 `public_key`（一行 OpenSSH 公钥），Agent 可以拿它去部署 `authorized_keys`（如果它本来就有其他途径登录服务器）。
- 可以选择设置私钥口令：卡片里填写，主进程用它加密私钥，口令本身是否保存遵循「记住口令」的选择。

### 4A.6 `list` 返回的数据会进入 Agent 上下文（**必须让产品和用户知情**）

`ssh_library.list` 和 `ssh.list_granted` 返回的是**解密后的非敏感字段**（名称、主机、端口、用户名、ProxyJump、标签）。这些字段会进入 Agent 上下文，也就会**发给模型供应商**，并留在 Agent 的会话记录里（DSH / Codex / Claude Code 各自保存）。服务端存的是密文，但这一路会把「哪些服务器、用什么用户名」暴露给第三方。私钥、口令、密码**永远不会**。

缓解措施（建议全部做）：

1. 只有开着「管理 SSH 库」（或「连接 SSH 服务器」）开关的会话才能调用 `list`，开关默认都是关的。
2. 每个条目有「允许 Agent 查看」标志（`agent_visible`，加密存在条目里），**默认值见 §7 Q2**（建议新条目默认「否」，由 Agent 提议添加的条目默认「是」）。`list` 只返回标记为可见的条目，再加上本会话里用户已授权的条目。
3. 备注默认不返回。只有条目单独勾选了「备注对 Agent 可见」时才返回。
4. 每次调用 `list` 都在会话里显示一条「Agent 读取了 SSH 库列表（N 条）」，让用户知道发生过。
5. 设置页的开关说明里写清楚：「开启后 Agent 能看到条目名称、主机和用户名，这些信息会发送给该 Agent 使用的模型服务。」

---

## 5. Web 第一版做不做：建议**不做**，放到第二版

理由：

1. **Web 现在连不到桌面端**：`DesktopHostService`（`backend/flux/core/desktop_host/service.py`）只是后端进程内存里的心跳，桌面端只向**自己本机的后端**登记。Web 所连的后端上永远没有桌面宿主，所以现有测试（`test_desktop_host.py`、`BuiltinBrowser.test.tsx`）断言 Web 一律显示「需要电脑」。要做到「Web 发起连接、由已连接的桌面端代为执行」，得先做一条 Web 到桌面的中继（这是 `doc/PERSONAL_MVP_RELEASE_DESIGN.md` 里被暂停的「路线 B」那一类基础设施），工作量远超 SSH 库本身。
2. **浏览器里没有系统钥匙串**：每次打开页面都要重新输入同步密码；DEK 只能放在页面 JS 里，而工作台页面会渲染大量外部内容（创作、Markdown、预览），XSS 的风险面比 Electron 主进程大得多。
3. **算法不是障碍**：WebCrypto 确实没有 Argon2id 和 XChaCha20，但 `hash-wasm` 和 `@noble/ciphers` 在浏览器里能跑，共享包从第一天起就在 vitest（jsdom 或 node）里跑同一组测试向量。所以 Web 第二版只需要做界面和 CSP 加固，加密部分不用返工。

第二版的范围建议：查看和编辑（在浏览器本地解密）+ 确认卡 + 「锁定」按钮 + 严格 CSP + 「需要电脑」的连接入口（等中继做好后再接通）。估计 3–4 天，不含中继。

---

## 6. PR 拆分、顺序和工作量

都从最新 main 开分支。依赖关系是 PR-1 和 PR-2 可以并行，PR-3 依赖它们两个，PR-4、PR-5 依赖 PR-3，PR-6、PR-7 依赖 PR-5。

| # | PR | 内容 | 主要文件 | 工作量 |
| --- | --- | --- | --- | --- |
| 1 | 密文存储（拆 1A/1B） | 1A：账号服务 4 张 `ssh_vault_*` 表、`/api/ssh-vault/*`、/reauth、限流、金丝雀测试（qiuli55/flux-cloud）；1B：Flux 本机中转 `/api/v1/ssh-vault/*`，无迁移。开关列放 PR-6 | 见 PR-1-账号服务方案.md |
| 2 | 加密共享包（**安全审查重点**） | 信封、Argon2id、XChaCha、HKDF、keyslot、恢复码（含校验位）、manifest、固定测试向量、负面测试（换 AAD、换条目、回滚） | `packages/vault-crypto/`（TS，同时给 desktop 和 web-dashboard 用） | 2–2.5 天 |
| 3 | 桌面主进程 vault | 解锁和锁定、safeStorage、缓存、同步、冲突处理（双方都保留并用中文提示）、墓碑、轮换、清空重建、IPC 和 preload | `apps/desktop/src/sshVault/{store,sync,ipc}.ts`、`preload.cts`、`main.ts` | 3–4 天 |
| 4 | 「SSH 库」页面 | 导航入口、列表和编辑器、建库和解锁、恢复码、修改密码、**私钥选择文件和粘贴（§3.6）**、口令提示、PPK 说明、生成和复制公钥、导入 `~/.ssh/config` | `web-dashboard/src/pages/SshVaultPage.tsx`、`components/ssh/*`、`shell/nav.ts`、`app/router.ts`、`sshVault/keys.ts`、`importers.ts` | 4–5 天 |
| 5 | SSH 连接和终端 | ssh2、ProxyJump、hostVerifier 和指纹确认框、xterm 终端窗口、打包配置（可选原生依赖不编译）、Win/Linux CI 实测 | `sshVault/ssh.ts`、终端组件、`electron-builder.yml`、`desktop-electron.yml` | 3–4 天 |
| 6 | Agent 连接 | `ssh_connect` 开关、`ssh.*` 工具、句柄授权、远程命令审批、输出擦除和脱敏、远程 Agent 终端展示 | `core/mcp/tools/ssh_tools.py`、`agent_capabilities/service.py`、`desktop_host/service.py`、`ExecAgentSettings.tsx` | 3 天 |
| 7 | **Agent 管理 SSH 库（新增）** | `manage_ssh_library` 开关、`ssh_library.list / propose_add / propose_update / generate_key`、秘密检测、确认卡（含凭据区）、自动化门槛、提议只放内存、`agent_visible` 和 list 审计提示 | `core/mcp/tools/ssh_library_tools.py`、`SshProposalStore`、`components/ssh/ProposalCard.tsx`、`sshVault/agent.ts`、`task_engine/approvals.py`（新审批类型） | 3–4 天 |
| 8 | （第二版）Web | §5 | — | 3–4 天，不含中继 |

**第一版合计约 20–26 个开发日**，不含审查返工和产品确认的等待时间。每个 PR 照常走流程：同一个 head 上安全审查和缺陷审查都通过、官方 CI 全绿、产品授权验收、用户同意后再合入。PR-2、PR-3、PR-7 要标注「安全审查重点：加密设计 / 秘密流向」。

---

## 7. 需要产品拍板的问题

1. ~~权威端放在哪台服务器~~ **已决：B 机账号服务（qiuli55/flux-cloud）。**
2. **Agent 能看到什么**：句柄和 `list` 返回里是否包含主机和用户名（建议包含，否则 Agent 很难判断该用哪台机器）？`agent_visible` 的默认值：建议用户自己添加的条目默认「否」，Agent 提议添加的条目默认「是」。备注默认不给 Agent 看，是否同意？
3. **锁定库时已打开的 SSH 会话**怎么处理：建议保持已有会话，只是不能再开新会话，Agent 句柄失效。空闲自动锁定的默认时长建议 30 分钟。
4. **同步密码强度**：至少 12 位，并且 zxcvbn 评分 ≥ 3？
5. **「不同于登录密码」的校验方式**：建库时同时输入登录密码，在本机比对（推荐，同步密码不出本机）；或者只做弱提示。
6. **清空重建的保护**：是否要求最近 10 分钟内重新登录过（防止令牌被盗后删库）？
7. **开关**：「连接 SSH 服务器」和「管理 SSH 库」分开（推荐，权限最小化），还是合并成一个？
8. **Web 上的确认卡**：第一版 Web 只显示「请先解锁 SSH 库，需在电脑上确认」，是否可以接受？Web 能否看到桌面会话里的卡片，取决于中继，这部分归入第二版。
9. **轮换语义**：修改同步密码或重新生成恢复码时，默认换 DEK 并重新加密全部条目（推荐，这样「旧密码失效」才真实成立），是否同意？
10. **上限**：每个库最多 500 条，单条最大 64 KiB，ProxyJump 最多 3 跳，是否合适？
11. **macOS**：没有真机，Keychain 路径只做实现和单测，真机部分列入「发版后复测」，是否同意？Windows 真机同理（不碰 `E:\flux`，除非产品另行安排）。
12. **私钥口令**：默认「记住口令」还是默认「每次询问」（建议默认记住，与「库里存私钥和密码，一起同步」保持一致）？

---

## 8. 验收设计（对应产品的验收要点和新增要求）

| 验收点 | 怎么验 |
| --- | --- |
| 数据库和接口里没有明文 | 金丝雀测试：用固定的假主机 `canary-host-…`、用户名、私钥、密码走完整流程，然后 `grep` SQLite 文件、PostgreSQL 往返的 dump、全部接口响应、所有日志文件、`~/.flux`，结果都必须为 0 |
| 新设备输入正确密码或恢复码能看到并使用全部条目 | 两个测试账号目录模拟两台设备：A 建库并写入 N 条，B 解锁后条目数和内容一致，并能连上测试 sshd（docker 里的 `linuxserver/openssh-server` 或 CI 里的 `sshd -D`） |
| 输错时用中文失败，并有次数限制 | 单测覆盖本地退避和服务端 429；文案快照测试 |
| 并发修改不丢数据 | 两台设备基于同一个 base_revision 修改同一条 → 后提交的一方收到 409 → 双方都保留并显示中文提示；测试断言最终两个版本都在 |
| 改密码后旧密码失效 | 轮换后用旧密码解锁失败；用旧 DEK 去解新条目也失败 |
| 会话记录和日志里没有秘密 | Agent 端到端测试：在 `ssh.exec` 的输出里故意回显密码，断言 run step、CAS、日志里只有 `[已隐藏]` |
| **开关关闭时 Agent 不能写** | 开关关闭时 `propose_add` 和 `propose_update` 返回 `manage_ssh_library_disabled` 和中文提示；打开后当前会话仍然被拒绝，下次对话才放行；关闭后待确认的提议立即撤销 |
| **不确认就不保存** | 拒绝、超时、会话结束、开关关闭：服务端条目数不变，本机缓存不变；自动化任务直接失败（`automation_approval_unavailable` / `ssh_vault_write`） |
| **Agent 参数里带私钥或密码会被拒绝** | 参数化测试：PEM、OpenSSH、PPK、base64 前缀、`user:pass@host`、`密码：xxx`、高熵串、非白名单键，全部被拒绝，并且错误详情里不回显原文 |
| **任何记录里都找不到私钥或密码** | 上面的金丝雀测试扩展到 Agent 管理路径：确认卡里粘贴金丝雀私钥并保存，然后 grep 会话记录、run step、日志、渲染进程的 localStorage 和 IndexedDB，都为 0 |
| **两种私钥输入方式都能连上** | 端到端测试：「选择文件」导入 `id_ed25519`（无扩展名）和 `key.pem`（PKCS#1 RSA），「粘贴」导入一个带口令的 OpenSSH 私钥（中途提示输入口令），三者都连上测试 sshd；PPK 和公钥给出指定的中文提示 |
| 生成密钥只把公钥交给 Agent | `generate_key` 的返回值只有 `public_key`；用这把私钥能连上测试 sshd（先写入它的 authorized_keys） |
| Windows / macOS 真机 | 没有真机的部分只做实现和单测，列入「发版后复测」，**不写成已通过** |

---

*（完）本方案没有改任何代码，没有动 `/workspace/b-account-service`，也没有触碰生产环境。*
