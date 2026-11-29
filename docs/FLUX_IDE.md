# Flux IDE 构建、更新与分发说明

Flux IDE 以 [VSCodium](https://github.com/VSCodium/vscodium) 发行版为底座，叠加 Flux
扩展、Flux Dark 主题、简体中文语言包与品牌化 `product.json`。本文说明供应链钉死、
更新通道边界、签名状态与目录契约。

## 1. 供应链：版本与 SHA-256 钉死

唯一可信来源是 [`scripts/flux_ide_upstream_lock.json`](../scripts/flux_ide_upstream_lock.json)：

| 资产 | 版本 | 说明 |
| --- | --- | --- |
| VSCodium win32-x64 | `1.143.17232` | GitHub 官方 release |
| VSCodium linux-x64 | `1.143.17232` | GitHub 官方 release |
| VSCodium linux-arm64 | `1.143.17232` | GitHub 官方 release |
| 中文语言包 `MS-CEINTL.vscode-language-pack-zh-hans` | `1.131.0` | Open VSX |

构建脚本（`scripts/build_flux_ide.sh` / `scripts/build_flux_ide_win.ps1`）**不再请求
`releases/latest` 或 Open VSX `/latest`**，统一调用
[`scripts/flux_ide_upstream.py`](../scripts/flux_ide_upstream.py)：

- 从 lock 解析 RID 对应的下载 URL 与 SHA-256；
- 初始 URL 必须是 HTTPS：VSCodium 只允许 `github.com` 且路径为
  `/VSCodium/vscodium/releases/download/...`，语言包只允许 `open-vsx.org`
  （如官方返回 302，仅允许跳到下文列出的官方内容主机）；
- 允许跟随 GitHub release 的官方 302（`objects.githubusercontent.com` /
  `release-assets.githubusercontent.com` / `github-releases.githubusercontent.com`），
  其它主机会立即失败；
- 中文语言包的初始 URL 仍然只允许 `open-vsx.org`；下载时允许它 302 到 Open VSX /
  Eclipse Foundation 的官方内容 CDN `openvsx.eclipsecontent.org`（HTTPS），除这两个
  主机外的重定向一律失败；
- 下载后以及 `VSCODIUM_ARCHIVE` / `VSCODIUM_TARBALL` /
  `VSCODE_LANGUAGE_PACK_VSIX` 指向的本地包都会强制校验 SHA-256，不匹配立即退出并
  打印期望值与实际值（只打印哈希，不涉及任何密钥）。

正式产物使用固定参数打包（条目排序、固定时间戳、`uid/gid=0`、`uname/gname` 为空），
并在 `apps/vscode-extension/release/` 生成标准 `sha256sum` 格式的
`flux-ide-<rid>.SHA256SUMS`。

### 更新 lock 的流程

1. 发现 VSCodium 安全更新或需要升级底座时，从官方 release 的 `.sha256` sidecar
   取得新版本与哈希；
2. 同时更新本文、`scripts/flux_ide_upstream_lock.json` 和
   `scripts/check_flux_ide_branding.py` 中的期望值；
3. 重新构建、跑完整校验与真机验收后再考虑外发。

> 中文语言包说明：Open VSX 当前没有与 VSCodium `1.143.17232` 匹配的 1.14x
> 语言包，只能钉住最新的 `1.131.0`（`engines.vscode = ^1.131.0`），界面可能缺部分译文。

## 2. 更新通道：默认手动，不连上游 VSCodium

当前阶段**不连接 VSCodium 更新源**：

- 默认删除 `product.json` 的 `updateUrl`，并保持 `update.mode = manual`；
- 只有显式设置环境变量 `FLUX_IDE_UPDATE_URL` 时，构建脚本才把它传给品牌化脚本；
- 品牌化脚本只接受可信 HTTPS 地址：必须有主机名、不能带用户名 / 密码，拒绝
  `http` / `file` / `javascript` 等协议，拒绝回环 / 私网 / 链路本地地址，拒绝
  VSCodium / Visual Studio / Microsoft（含 Marketplace）等被禁域名。

```bash
# 默认：手动更新，不写 updateUrl
bash scripts/build_flux_ide.sh win32-x64

# 仅在 Flux 自己的发布源就绪后使用
FLUX_IDE_UPDATE_URL=https://updates.example.com/flux-ide \
  bash scripts/build_flux_ide.sh win32-x64
```

跟进 VSCodium 安全补丁的策略是**重建**，不是开启上游自动更新：发现安全更新后，
更新 lock 中的版本与官方 SHA-256，重新构建并走审查 / 验收流程。

## 3. 产物状态：CI 未签名，仅供内测验收

- **CI 构建产物未签名，仅供内测验收，不可直接作为正式发行包外发。**
- 正式签名证书的配置位预留为 `FLUX_IDE_SIGNING_CERT` / `FLUX_IDE_SIGNING_KEY`；
  脚本检测到未配置就跳过签名。仓库内不放任何证书或私钥，也不打印密钥。
- GitHub Actions 的 Artifact 不是发行包，不应直接分发。

## 4. 目录契约与启动入口

产物根目录为 `flux-ide/`，与 `apps/desktop-avalonia/Services/IdeLauncher.cs` 对齐：

```
flux-ide/
  VSCodium.exe                 # Windows 主程序（IdeLauncher 第一候选）
  bin/flux-ide.cmd             # Windows 手工入口（带 --locale=zh-cn）
  bin/flux-ide                 # Linux 包装脚本（带 --locale=zh-cn）
  resources/app/product.json   # 已品牌化
  extensions/                  # Flux 扩展 + 中文语言包
```

- Windows **不再**生成 `bin/flux-ide.exe`。它是缺少 `resources/` 与旁边的
  `ffmpeg.dll` 的主程序副本，手工入口只保留 `flux-ide.cmd`；IdeLauncher 直接探测
  `flux-ide/VSCodium.exe`。
- Windows 图标只替换应用主图标 `code.ico` / `default.ico`，并另放
  `flux-ide.ico`；`python.ico`、`javascript.ico`、`c.ico` 等文件类型图标保持原样。

## 5. 已知限制

- `product.json` 的 `urlProtocol=flux-ide` 在 Windows 上可能注册 `flux-ide://` 协议，
  但**当前 Flux 扩展未注册 `UriHandler`**，不要把该协议当成已支持的外部打开能力。
- 当前版本需手动检查 / 更新；欢迎页与 README 中也有相同说明。

## 6. 本地校验

```bash
python3 scripts/check_flux_ide_branding.py
bash -n scripts/build_flux_ide.sh

cd apps/vscode-extension
npm ci --no-audit --no-fund
npm run typecheck
npm test
npm run build
```

CI（`.github/workflows/flux-ide-windows.yml`）在组装前运行同一套品牌化校验与扩展
typecheck / 单测 / build，组装后再用
`python scripts/check_flux_ide_branding.py --artifact <解压目录>` 复查实际产物。
