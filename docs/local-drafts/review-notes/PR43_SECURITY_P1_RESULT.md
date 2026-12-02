# PR #43 安全 P1 修复结果

## 结论

已移除「升级时自动把遗留 `cloud.json` 会话升为本机主人」的行为。安全审查提出的唯一新增
P1 已处理；#41 已修的 P0/P1（logout 不解绑、未鉴权公网不能清服务器单例、非本实例 403、
云令牌必须属于本实例等）均未回退。

## 自动升主如何被拿掉

- 删除 `backend/flux/main.py` 里的 `_migrate_legacy_owner()`：它此前会在
  `create_app()` 启动时读取遗留会话并直接 `save_owner`。
- 新增 `_warn_legacy_session_without_owner()`，启动期只做判断与告警，**不写任何文件**：
  - 已有本机主人 → 不告警；
  - 已配置 `FLUX_CLOUD_ALLOWED_USERS` → 不告警（合法用户有明确授权来源）；
  - 有遗留 `cloud.json`、会话带 `user_id`、但既无主人也无允许名单 → 打 warning，
    明确说明**不会**把该会话自动升为主人，需要本机主人鉴权后绑定，或配置允许名单。
- `main.py` 不再导入 `CloudOwner` / `save_owner`。

关键点：遗留 `cloud.json` 仍留在磁盘上（不自动清理），但它不再构成任何授权。启动后实例
保持「未绑定」，直到本机主人完成鉴权。

## 绑定现在发生在哪里

绑定入口保持不变，仍在 `backend/flux/api/v1/cloud.py`：

- `_remember_server_session()` 只在 `is_local_owner_request()` 为真时被调用：
  - 回环直连且无转发头（`is_trusted_local`）；
  - 或携带有效的 `FLUX_AUTH_TOKEN`。
- 触发点为 `/cloud/exchange`、`/cloud/refresh`、以及 `/cloud/session` 的本机续期路径。
- 公网请求即使验签通过，也只能拿到自己的 cookie；不属于本实例时返回 403，不写服务器
  单例、不绑定主人。

## 注释与部署说明的修正

- 函数注释改为符合历史事实：**#41 修复之前**，未鉴权的公网 `/cloud/exchange` 等就能把
  任意账号写进服务器单例 `~/.flux/cloud.json`；因此从旧版本升级时残留会话不能证明主人
  身份，启动期自动 `save_owner` 会把攻击者账号升成持久主人。
- 删除了原先「修复前公网登录只写 cookie、不绑定主人 / 不写服务器单例」这一与 main 实际
  历史不符的说法。
- `deploy/flux-server.env.example` 删除了「启动时会自动把该会话用户迁移为本机主人」；
  改为说明遗留 `cloud.json` **不会**自动升主，从当前 main 升级时请配置
  `FLUX_CLOUD_ALLOWED_USERS`，或在本机回环 / 带 `FLUX_AUTH_TOKEN` 再登录一次完成绑定，
  并保留「公网官方 Web 无法自行完成首次绑定」。

## 测试改动

`backend/tests/test_cloud_auth_binding.py` 的 P1 迁移用例改写为：

- `test_create_app_does_not_promote_legacy_session_to_owner`
  - 遗留会话 + 无主人 + 无允许名单：`create_app()` 后主人文件仍不存在；
  - 该 `user_id` 的云令牌访问 REST 返回 401，不能仅因启动被当成主人放行。
- `test_create_app_does_not_override_existing_owner`
  - 已有合法主人时，遗留会话不会覆盖主人。
- `test_create_app_does_not_bind_session_without_user_id`
  - 无 `user_id` 的会话仍不产生空绑定。
- 本机主人绑定路径由既有用例继续覆盖且未改动：
  `test_loopback_exchange_binds_server_owner`、
  `test_public_with_local_token_exchange_binds_server_owner`。

只对改动过的 Python 文件执行了 `ruff format` / `ruff check`，未改动 issue #3 或其它无关文件。

## 测试命令与结果

```bash
cd /workspace/flux-fix-pr41-defects/backend
flock /workspace/.pytest.lock /workspace/flux-security-review-fixes/.venv/bin/python \
  -m pytest --tb=short tests/test_cloud_auth_binding.py tests/test_rest_auth.py
```

最终结果：**57 passed in 12.86s**（exit 0）。

> 说明：仓库 `addopts` 已含 `-q`，额外再加 `-q` 会变成 `-qq` 并隐藏汇总行；上面的最终
> 计数用的是不再重复 `-q` 的一次运行。

## 未测项（如实说明）

- 未跑全量 pytest，只跑了与本次改动直接相关的 `test_cloud_auth_binding.py` 与
  `test_rest_auth.py`。
- 未跑 OpenAPI 相关测试（本次未改路由/模型，风险低）。
- 未在真实部署上用真实 `~/.flux/cloud.json` 做升级演练，也没有连接真实账号云做端到端登录。
- 启动告警日志本身没有单独的断言用例（行为已由「不留主人文件 + 401」用例兜住）。

## 边界

未 commit、未 push、未开新 PR、未合入、未升版本、未部署；只改本工作树。
