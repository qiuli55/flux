# BE-07 创作接口扩展 — 实现说明（产品 10 条裁定已落地）

分支：`feat/be-07-page-editable`（PR #77 工作树）
基线：`457bfaf feat(artifacts): 增加交互页面可编辑项与列表缩略图（BE-07）`
范围：只做 1 对 1 创作；未新增 `/api/v1/groups`，未改 B 机账号服务，未实现 BE-01 / BE-03 / BE-08 / BE-09。

## 0. 10 条裁定逐条落地

| # | 裁定 | 落地方式 | 锁住它的测试 |
| --- | --- | --- | --- |
| 1 | 空 `values: {}` 允许保存、不升版本 | `PUT /editable` 在 `base_version` 合法时直接返回当前完整对象，不调用 `repository.update`、不追加快照、不改 HTML；`values` 缺失/非对象仍 400；过期且不 `force` 仍 409，`force=true` 返回 200 但不升版本 | `test_editable_empty_values_is_ok_without_bumping_version`；旧用例已把空对象移出 400 列表 |
| 2 | label 缺失时中文兜底，不显示 key | `text`→「文字 N」、`color`→「颜色 N」、`image`→「图片 N」；同 type 按文档顺序从 1 编号，即使只有一项也带序号；已填写的非空 label 原样保留且不占编号 | `test_missing_label_falls_back_to_numbered_chinese`、`test_fallback_labels_number_per_type_and_keep_explicit_labels`、`test_editable_labels_are_chinese_not_keys`（API 响应断言 label != key） |
| 3 | 未知 type 直接忽略节点 | 仅 `text` / `color` / `image` 为已知类型（缺省 text）；其它 `data-flux-editable-type` 不进 GET `fields`，PUT 不写回，values 带该 key 视为未知 key → 400。删除了「未知 type 按 text 处理」 | `test_unknown_type_nodes_are_ignored`、`test_editable_unknown_type_is_hidden_and_rejected` |
| 4 | 颜色统一大写 `#RRGGBB` | 保持现状：GET 的 `value` / `options` 与 PUT 回写的 style 都大写 | 既有 `test_declared_fields_shape_and_order`、`test_color_falls_back_to_data_value_and_ignores_invalid_options`、`test_apply_text_escapes_and_preserves_undeclared_markup` |
| 5 | 嵌套声明不能静默覆盖 | GET 只返回最外层字段，`data.nested_ignored=true` 且 `nested_ignored_keys` 为内层 key（文档顺序、去重）；PUT 只要存在嵌套声明就 422 `validation_error` / `data.reason=nested_editable`，原 HTML 与 version 不变；不嵌套页面为 `false` / `[]` | `test_nested_declarations_are_reported_on_get`、`test_unknown_nested_type_does_not_count_as_nested`、`test_nested_declarations_reject_put_even_for_outer_only`、`test_non_nested_page_has_clean_nested_flags`、`test_editable_nested_declarations_are_reported_and_rejected` |
| 6 | 未闭合标签保持现状 | 未闭合 text 不进 GET、不回写；color 只改开始标签，未闭合仍可回写 | 既有 `test_malformed_html_degrades_without_crashing` |
| 7 | 缩略图视口 390×546、仍 2 倍图 | `THUMBNAIL_WIDTH/HEIGHT = 390/546`，`THUMBNAIL_SCALE = 2.0`（PNG 780×1092）；同步更新 header / meta 断言 | `test_thumbnail_url_and_cache_key`、`test_thumbnail_png_returns_image`（`X-Thumbnail-Size: 390x546`） |
| 8 | 外部资源全部阻断 | 保持 `file://` + `--host-resolver-rules=MAP * ~NOTFOUND` 等离线参数不变，并补测试锁住参数仍传给截图函数 | `test_page_thumbnail_cache_hit_and_refresh` 断言 `extra_args` 含离线参数、视口与倍率 |
| 9 | Chromium 不可用时列表省略 `thumbnail_url` | 列表先用 `find_chromium()` 廉价探测；找不到则省略字段（不是 null），找到才给 URL；列表不因截图失败 5xx。`GET .../thumbnail.png` 仍 503 `thumbnail_unavailable`，中文说明 | `test_thumbnail_png_without_chromium_is_unavailable`（None → 列表无字段 + 接口 503；路径 → 列表有 URL）、`test_list_page_thumbnail_url_and_design_available` |
| 10 | `design_available` 30 秒 TTL 缓存、失败/超时快 | 新增进程内缓存（`time.monotonic()`，TTL 30s）缓存可达性与同一次 `GET /api/designs` 的列表项；列表请求使用命名常量 `DESIGN_SNAPSHOT_TIMEOUT_SECONDS = 2.0`，**不改**全局 `settings.design_studio_timeout_seconds`（60s）；成功 / 失败 / 超时都缓存；提供 `clear_design_snapshot_cache()`，artifacts 测试夹具自动清 | `test_design_snapshot_is_cached_between_list_requests`、`test_design_snapshot_cache_expires_after_30_seconds`、`test_design_snapshot_timeout_fails_fast_and_is_cached`、`test_design_snapshot_failure_is_false_and_cached` |

## 1. 改了哪些文件

| 文件 | 改动 |
| --- | --- |
| `backend/flux/core/artifacts/editable.py` | 重写声明解析：已知类型白名单（text/color/image）、中文 label 编号兜底、image 字段与安全 URL 回写、嵌套声明检测与 422；`scan_page()` 同时返回字段与 `nested_ignored*` |
| `backend/flux/core/page_thumbnail.py` | `THUMBNAIL_WIDTH/HEIGHT` 改为 390/546（scale 仍 2.0） |
| `backend/flux/api/v1/artifacts.py` | GET `/editable` 返回嵌套标记；PUT 支持空 values（不写库）；列表用 `find_chromium()` 决定是否给 `thumbnail_url`；`design_available` + 列表项 30s 快照缓存、2s 短超时、`clear_design_snapshot_cache()`；OpenAPI schema 同步 |
| `backend/tests/test_artifact_editable.py` | 更新 label / 未知 type / 嵌套 / 尺寸断言，新增 image、离线参数、编号等用例 |
| `backend/tests/test_artifacts_api.py` | 更新空 values、label、未知 type、嵌套、390×546、Chromium 探测；新增 4 条设计工作室缓存 / 超时用例；夹具自动清缓存 |
| `docs/openapi.json` | 由 `scripts/export_openapi.py` 重新导出，未手改 |

未新增数据库迁移；缩略图仍只落磁盘缓存。

## 2. 接口行为

### GET `/api/v1/artifacts/{artifact_id}/editable`

成功 `data`：

```json
{
  "version": 4,
  "fields": [
    {"key": "title", "label": "页面标题", "type": "text", "value": "一杯好茶", "max_length": 60},
    {"key": "bg", "label": "颜色 1", "type": "color", "value": "#FFFCF7", "options": ["#FFFCF7"]},
    {"key": "hero", "label": "图片 1", "type": "image", "value": "https://cdn.example/hero.png"}
  ],
  "nested_ignored": false,
  "nested_ignored_keys": []
}
```

- 无声明 → `fields: []`，HTTP 200。
- 未知 type 节点不出现；嵌套时只出现最外层，`nested_ignored=true`，内层 key 在
  `nested_ignored_keys`（文档顺序、去重）。
- `label` 缺失/空白：text→「文字 N」、color→「颜色 N」、image→「图片 N」；同 type 独立编号，
  作者已填写的 label 原样保留且不占编号。即使只有一项也带序号。
- image 的 `value` 优先取 `src`，没有再取 `data-flux-editable-value`。

### PUT `/api/v1/artifacts/{artifact_id}/editable`

- `base_version` 必填整数；`values` 必填对象，值必须字符串。
- `values: {}`：返回 200 + 当前完整对象，不写库、不升版本、不追加历史；过期 `base_version`
  且不 `force` 仍 409，`force=true` 返回 200 且仍不升版本。
- `force` 可选布尔。
- 未知 key / 值不是字符串 → 400；文本超长、颜色格式/色板、非法图片地址 → 422。
- 页面存在嵌套声明：无论 values 是否只改外层，一律 422
  `code=validation_error`、`data.reason=nested_editable`，中文 message 提示去掉嵌套后重试，
  原 HTML 与 version 不变。
- image：只接受安全的 `http(s)` 绝对 URL，写回 `src`（若节点已有
  `data-flux-editable-value` 一并同步）；`javascript:` / `data:` / `file:` / 任意 HTML /
  含空白或 `<` `>` 的串 → 422 `data.reason=invalid_image_url`。

### GET `/api/v1/artifacts` 扩展

- `metadata.design_available`：设计工作室可达为 true，失败 / HTTP >= 400 / 非 JSON / 超时为 false；
  结果连同设计稿列表项缓存 **30 秒**，命中缓存不再请求上游。
- 列表探测使用 **2.0 秒** 短超时（`DESIGN_SNAPSHOT_TIMEOUT_SECONDS`）；全局
  `design_studio_timeout_seconds=60` 保持不变，设计稿详情 / 保存等接口不受影响。
- `type=page` 且 `find_chromium()` 找到可执行文件时才带 `thumbnail_url`；否则省略字段
  （不是 null）。列表本身不截图、不因截图失败 5xx。

### GET `/api/v1/artifacts/{artifact_id}/thumbnail.png`

- 390×546 CSS 视口、2 倍设备像素 → PNG 780×1092；响应头 `X-Thumbnail-Size: 390x546`、
  `X-Thumbnail-Scale: 2.0`。
- Chromium 不可用 / 截图失败 → 503，`code=thumbnail_unavailable`，中文 message。
- 仍为 `file://` 离线渲染，`--host-resolver-rules=MAP * ~NOTFOUND` 等参数阻断外部域名。

## 3. 测试命令与结果

工作目录 `/workspace/flux-be-07`，使用共享 venv 与锁（不另建 3.10 环境）：

```bash
PYTHONPATH=/workspace/flux-be-07/backend flock /workspace/.pytest.lock \
  /workspace/flux/.venv/bin/python -m pytest -q \
  backend/tests/test_artifacts_api.py \
  backend/tests/test_artifact_editable.py \
  backend/tests/test_openapi_contract.py \
  backend/tests/test_designs_api.py
```

结果：**98 passed, 1 warning**（`starlette.testclient` 的 httpx 弃用提醒；exit code 0）。

本机共享 venv 是 Python 3.13；已用 `ast.parse(..., feature_version=(3, 10))` 对改过的 Python
做过 3.10 语法检查，均通过，且没有引入 3.11+ 标准库 / 语法。正式 3.10 与全量 pytest 由维护者复验。

另外：

```bash
cd /workspace/flux-be-07 && /workspace/flux/.venv/bin/python scripts/export_openapi.py
# 已写入 docs/openapi.json（210 条路径）
/workspace/flux/.venv/bin/python -m ruff format <改过的 Python>
/workspace/flux/.venv/bin/python -m ruff check <改过的 Python>
# All checks passed!
```

## 4. 未测项

- **真实 Chromium 出图未在本沙箱作为通过条件**：沙箱内 headless 截图可能超时；API 层用
  monkeypatch 锁住 200 / 503 / 缓存 / header / 参数。真实出图按下方「部署机截图验收」在部署机执行。
- 未跑全量 pytest（按要求只跑上面四个文件）；未自建 Python 3.10 环境（由维护者本机复验）。
- 未接真实 Luma Studio，设计工作室仍用 `httpx.MockTransport`；未做 App / Android 联调。
- 未压测超大 HTML（接近 16 MiB）的解析 / 回写性能。
- 缩略图缓存清理（7 天 / 300 张）复用设计稿预览的 `_prune_cache`，未为 page 子目录另写清理测试。
- 嵌套检测基于 HTML 解析栈：未闭合的外层声明会按浏览器语义把后续节点视为其子节点；本次未额外定义
  「未闭合声明的嵌套」产品行为。
- 空 `values: {}` 与嵌套页面同时出现时按裁定 1 直接返回 200（不写入即无覆盖风险）；该组合未单独锁测试。

## 5. 部署机截图验收（可直接放进 PR 正文）

在已安装 Flux 后端依赖、且能找到 Chromium / Chrome 的部署机上执行。以下命令以仓库根为
`/opt/flux`、venv 为 `/opt/flux/.venv` 为例，按实际路径替换；令牌使用占位符，**不要把真实令牌写进文档**。

### 5.1 确认 `find_chromium()` 有结果

```bash
cd /opt/flux
PYTHONPATH=backend /opt/flux/.venv/bin/python - <<'PY'
from flux.core.design_preview import find_chromium
path = find_chromium()
print("chromium:", path)
assert path, "未找到 Chromium/Chrome，请安装或设置 FLUX_CHROMIUM_BIN"
PY
```

预期：打印一个可执行文件路径（如 `/usr/bin/chromium` / `/usr/bin/google-chrome`），不是 `None`。

### 5.2 直接渲染一张页面缩略图

```bash
cd /opt/flux
PYTHONPATH=backend /opt/flux/.venv/bin/python - <<'PY'
import asyncio
import struct
from pathlib import Path

from flux.core.page_thumbnail import render_page_thumbnail_png

html = (
    "<!doctype html><html><body style='margin:0;background:#fff'>"
    "<h1 style='font:600 32px sans-serif'>Flux 缩略图验收</h1>"
    "</body></html>"
)
png, meta = asyncio.run(
    render_page_thumbnail_png(
        "deploy-check",
        1,
        html,
        refresh=True,
        cache_dir=Path("/tmp/flux-page-thumb-cache"),
    )
)
out = Path("/tmp/flux-page-thumb.png")
out.write_bytes(png)

width, height = struct.unpack(">II", png[16:24])  # PNG IHDR 宽高
print("magic :", png[:8])
print("meta  :", meta)
print("pixels:", width, height)
assert png[:8] == b"\x89PNG\r\n\x1a\n", "不是 PNG"
assert (meta["width"], meta["height"], meta["scale"]) == (390, 546, 2.0)
assert (width, height) == (780, 1092), (width, height)
print("OK ->", out)
PY
```

预期：

- `magic : b'\x89PNG\r\n\x1a\n'`
- `meta  : {'width': 390, 'height': 546, 'scale': 2.0, 'cached': False}`
- `pixels: 780 1092`
- 最后打印 `OK -> /tmp/flux-page-thumb.png`，可直接打开检查中文字体与首屏内容。

### 5.3 通过已鉴权接口再验一次

先准备一个 `type=page` 的产物 id，并用有效访问令牌请求（占位符不要替换成真实值写进仓库）：

```bash
FLUX_BASE='http://127.0.0.1:8000'
ARTIFACT_ID='<页面产物 id>'
TOKEN='<在此粘贴有效 Authorization Bearer 令牌或使用已登录 Cookie>'

curl -fsS \
  -H "Authorization: Bearer $TOKEN" \
  "$FLUX_BASE/api/v1/artifacts/$ARTIFACT_ID/thumbnail.png" \
  -o /tmp/flux-page-thumb-api.png

python3 - <<'PY'
import struct
data = open("/tmp/flux-page-thumb-api.png", "rb").read()
assert data[:8] == b"\x89PNG\r\n\x1a\n", "不是 PNG"
width, height = struct.unpack(">II", data[16:24])
print("pixels:", width, height)
assert (width, height) == (780, 1092), (width, height)
print("OK")
PY
```

也可以看响应头确认尺寸：

```bash
curl -fsSI \
  -H "Authorization: Bearer $TOKEN" \
  "$FLUX_BASE/api/v1/artifacts/$ARTIFACT_ID/thumbnail.png" \
  | grep -i '^X-Thumbnail-'
```

预期：`X-Thumbnail-Size: 390x546`、`X-Thumbnail-Scale: 2.0`、`X-Thumbnail-Version: <当前版本>`；
PNG 实际像素 780×1092。

### 5.4 找不到 Chromium 时的预期

移除 / 隐藏 Chromium（或设置 `FLUX_CHROMIUM_BIN=/nonexistent`）后：

```bash
curl -sS -o /tmp/thumb-error.json -w '%{http_code}\n' \
  -H "Authorization: Bearer $TOKEN" \
  "$FLUX_BASE/api/v1/artifacts/$ARTIFACT_ID/thumbnail.png"
cat /tmp/thumb-error.json
```

预期：HTTP `503`，响应体是统一信封，`"code": "thumbnail_unavailable"`，`message` 为简体中文
（说明本机没有可用的 Chromium 或截图失败）。同时 `GET /api/v1/artifacts` 里该 page 项应
**没有** `thumbnail_url` 字段（不是 `null`）。

## 6. 其它说明

- 颜色统一大写、外部资源阻断、未闭合标签忽略三项行为未改变；其中颜色与未闭合有原测试兜底，
  外部资源参数新增了断言。
- `scripts/export_openapi.py` 重新导出后 `docs/openapi.json` 包含：`image` 类型、
  `nested_ignored` / `nested_ignored_keys`、空 `values` 与 422 `nested_editable` 的说明。
- 未 commit / push / rebase / 合入 / 升版本 / 部署。
