你在 /workspace/flux-account-security（分支 feat/android-account-security）修一个必须修的 bug，只改这个 worktree。

Bug：`CloudApi.webSession()` 现在用 `getJson("api/auth/web-session", accessToken)`，发出的是 GET。账号云约定的接口是：

- POST /api/auth/web-session
- 需要登录：Authorization: Bearer <access_token>
- 响应 JSON：{"url":"https://.../api/auth/web-session/enter?code=...","expires_in":秒}

现有 `postJson()` 没有带 Authorization 头，所以不能只把 GET 改成无头的 POST。请让 `webSession` 发带 Bearer 的 POST（可给 postJson 增加可选 accessToken，或新增私有 postJsonAuth）。空 body 用 `{}` 即可。

仍然校验返回的 url 非空；解析失败时保持现有中文错误。不要改版本号（0.9.19 / 1004），不要 push，不要开 PR。

若能在不引入新依赖的前提下补一个针对该方法 HTTP 方法/请求头的测试就补；否则至少保证现有测试不被破坏。

修完后在本分支再提交一次，说明是修复 web-session 必须用 POST + Bearer。可在提交说明加 Co-authored-by: Claude Code <noreply@anthropic.com>。

把简短结果写到 /workspace/flux-account-security-notes/fix-websession-result.md。
