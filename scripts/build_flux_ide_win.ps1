# 组装 Flux IDE（Windows win32-x64）：VSCodium 底座 + Flux 扩展 + 中文语言包 + 深度品牌化。
#
# 用法（在仓库根执行）:
#   pwsh scripts/build_flux_ide_win.ps1
#   $env:VSCODIUM_ARCHIVE = "D:\vscodium-win32-x64.zip"; pwsh scripts/build_flux_ide_win.ps1
#   $env:VSCODE_LANGUAGE_PACK_VSIX = "D:\langpack.vsix"; pwsh scripts/build_flux_ide_win.ps1
#   $env:FLUX_IDE_UPDATE_URL = "https://updates.example/flux-ide"; pwsh scripts/build_flux_ide_win.ps1
#
# 供应链:
#   版本 / 下载地址 / SHA-256 全部来自 scripts/flux_ide_upstream_lock.json，
#   由 scripts/flux_ide_upstream.py 统一下载、校验、稳定打包并生成 SHA256SUMS。
#   不再请求 GitHub releases/latest 或 Open VSX /latest。
#
# 产物:
#   apps/vscode-extension/release/flux-ide-win32-x64.zip（zip 根目录就是 flux-ide/）
#   apps/vscode-extension/release/flux-ide-win32-x64.SHA256SUMS
#
# 目录契约（与 apps/desktop-avalonia/Services/IdeLauncher.cs 对齐）:
#   flux-ide/VSCodium.exe              # 保留文件名（IdeLauncher 第一候选）
#   flux-ide/bin/flux-ide.cmd          # 手工启动入口（带 --locale=zh-cn）
#   flux-ide/resources/app/product.json # 已品牌化
#   flux-ide/extensions/               # Flux 扩展 + 中文语言包
#
# 注意：CI 构建产物未签名，仅供内测验收，不可直接作为正式发行包外发。
param(
    [string]$Rid = "win32-x64"
)

$ErrorActionPreference = "Stop"

# Windows 控制台默认 cp1252；强制 Python 以 UTF-8 读写 stdio，
# 否则品牌化脚本打印中文会抛 UnicodeEncodeError 并导致构建失败。
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

if ($Rid -ne "win32-x64") {
    throw "本脚本只构建 Windows win32-x64（收到: $Rid）"
}

$Root = Split-Path -Parent $PSScriptRoot
$Ext = Join-Path $Root "apps/vscode-extension"
$Work = Join-Path $Root "build/flux-ide-$Rid"
$Stage = Join-Path $Work "flux-ide"
$Release = Join-Path $Ext "release"
$Vsix = Join-Path $Ext "flux-vscode-0.1.0.vsix"
$Icons = Join-Path $Ext "media/icons"
$Defaults = Join-Path $Root "scripts/flux_ide_defaults.json"
$Brand = Join-Path $Root "scripts/brand_flux_ide_product.py"
$Upstream = Join-Path $Root "scripts/flux_ide_upstream.py"

function Fail([string]$Message) {
    Write-Error $Message
    exit 1
}

function Get-Python {
    foreach ($name in @("python", "python3", "py")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    Fail "未找到 Python；品牌化与供应链校验需要 Python 3"
}

function Invoke-Upstream {
    param([string[]]$Arguments)
    & $python $Upstream @Arguments
    if ($LASTEXITCODE -ne 0) {
        Fail "上游供应链助手执行失败：$($Arguments -join ' ')"
    }
}

function Expand-Vsix([string]$Path, [string]$Destination, [string]$TempDir) {
    if (Test-Path $TempDir) { Remove-Item $TempDir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $TempDir, $Destination | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($Path, $TempDir)
    $inner = Join-Path $TempDir "extension"
    if (-not (Test-Path $inner)) { Fail "vsix 解包后找不到 extension/ 目录：$Path" }
    Copy-Item -Path (Join-Path $inner "*") -Destination $Destination -Recurse -Force
}

$python = Get-Python

Write-Host "== 1/7 构建扩展 =="
Push-Location $Ext
try {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { Fail "npm ci 失败" }
    npm run build
    if ($LASTEXITCODE -ne 0) { Fail "npm run build 失败" }
    npm run package
    if ($LASTEXITCODE -ne 0) { Fail "npm run package 失败" }
}
finally {
    Pop-Location
}

Write-Host "== 2/7 准备 VSCodium 底座 =="
$version = ((& $python $Upstream resolve --rid $Rid --field version) -join "").Trim()
if ($LASTEXITCODE -ne 0) { Fail "读取上游 lock 失败" }
$url = ((& $python $Upstream resolve --rid $Rid --field url) -join "").Trim()
if ($LASTEXITCODE -ne 0) { Fail "读取上游 lock 失败" }
Write-Host "VSCodium $version（$Rid）"

if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

$archive = $env:VSCODIUM_ARCHIVE
if ($archive) {
    if (-not (Test-Path $archive)) { Fail "本地底座包不存在：$archive" }
    Write-Host "使用本地底座包: $archive"
    Invoke-Upstream -Arguments @("verify", "--rid", $Rid, "--file", $archive)
    Expand-Archive -Path $archive -DestinationPath $Stage -Force
}
else {
    $zip = Join-Path $Work "vscodium-$Rid.zip"
    New-Item -ItemType Directory -Force -Path $Work | Out-Null
    Invoke-Upstream -Arguments @("download", "--rid", $Rid, "--out", $zip)
    Expand-Archive -Path $zip -DestinationPath $Stage -Force
}

# VSCodium 的 zip 可能自带一层顶层目录，统一摊平到 $Stage。
if (-not (Test-Path (Join-Path $Stage "VSCodium.exe"))) {
    $entries = @(Get-ChildItem -Force $Stage)
    if ($entries.Count -eq 1 -and $entries[0].PSIsContainer) {
        $inner = $entries[0].FullName
        Get-ChildItem -Force $inner | Move-Item -Destination $Stage -Force
        Remove-Item $inner -Recurse -Force
        Write-Host "已摊平底座顶层目录: $($entries[0].Name)"
    }
}
if (-not (Test-Path (Join-Path $Stage "VSCodium.exe"))) {
    Fail "VSCodium 底座解压后找不到 VSCodium.exe"
}

Write-Host "== 3/7 准备中文语言包（Open VSX） =="
$langVersionLock = ((& $python $Upstream resolve --langpack --field version) -join "").Trim()
if ($LASTEXITCODE -ne 0) { Fail "读取语言包 lock 失败" }
Write-Host "中文语言包 $langVersionLock（注意：Open VSX 暂无 1.143 匹配包，可能缺部分译文）"

$langpack = $env:VSCODE_LANGUAGE_PACK_VSIX
if (-not $langpack) {
    $langpack = Join-Path $Work "vscode-language-pack-zh-hans.vsix"
    if (-not (Test-Path $langpack)) {
        Invoke-Upstream -Arguments @("download", "--langpack", "--out", $langpack)
    }
}
else {
    Invoke-Upstream -Arguments @("verify", "--langpack", "--file", $langpack)
}
if (-not (Test-Path $langpack)) { Fail "中文语言包 vsix 不存在：$langpack" }

Write-Host "== 4/7 预装扩展 =="
$extensionsDir = Join-Path $Stage "extensions"
New-Item -ItemType Directory -Force -Path $extensionsDir | Out-Null
Expand-Vsix $Vsix (Join-Path $extensionsDir "flux.flux-vscode-0.1.0") (Join-Path $Work "vsix-unpack")

$langTmp = Join-Path $Work "vsix-unpack-lang"
if (Test-Path $langTmp) { Remove-Item $langTmp -Recurse -Force }
New-Item -ItemType Directory -Force -Path $langTmp | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::ExtractToDirectory($langpack, $langTmp)
$langExtension = Join-Path $langTmp "extension"
if (-not (Test-Path $langExtension)) { Fail "中文语言包解包后找不到 extension/ 目录" }
$langVersion = (Get-Content -Raw -Path (Join-Path $langExtension "package.json") | ConvertFrom-Json).version
if ($langVersion -ne $langVersionLock) {
    Fail "中文语言包版本与 lock 不一致：lock=$langVersionLock 实际=$langVersion"
}
$langDest = Join-Path $extensionsDir "ms-ceintl.vscode-language-pack-zh-hans-$langVersion"
if (Test-Path $langDest) { Remove-Item $langDest -Recurse -Force }
New-Item -ItemType Directory -Force -Path $langDest | Out-Null
Copy-Item -Path (Join-Path $langExtension "*") -Destination $langDest -Recurse -Force
Write-Host "已预装 Flux 扩展与中文语言包（$langVersion）"

Write-Host "== 5/7 品牌化 product.json =="
$product = Join-Path $Stage "resources/app/product.json"
if (-not (Test-Path $product)) { $product = Join-Path $Stage "product.json" }
if (-not (Test-Path $product)) { Fail "在底座里找不到 product.json" }
$brandArgs = @($Brand, $product, "--platform", "win32", "--defaults", $Defaults)
if ($env:FLUX_IDE_UPDATE_URL) {
    # 只有显式配置时才写入 updateUrl；品牌化脚本会校验必须是可信 HTTPS 地址。
    $brandArgs += @("--update-url", $env:FLUX_IDE_UPDATE_URL)
    Write-Host "更新通道: $env:FLUX_IDE_UPDATE_URL"
}
else {
    Write-Host "更新通道: 手动更新（未配置 FLUX_IDE_UPDATE_URL，不写 updateUrl）"
}
& $python @brandArgs
if ($LASTEXITCODE -ne 0) { Fail "product.json 品牌化失败" }

Write-Host "== 6/7 替换图标并写入启动入口 =="
# 只替换应用主图标（code.ico / default.ico）并另放 flux-ide.ico，
# 保留 python.ico / javascript.ico / c.ico 等文件类型图标。
foreach ($dir in @((Join-Path $Stage "resources/app/resources/win32"), (Join-Path $Stage "resources/win32"))) {
    if (-not (Test-Path $dir)) { continue }
    Invoke-Upstream -Arguments @("replace-win32-icons", "--dir", $dir, "--icon", (Join-Path $Icons "flux-ide.ico"))
}
Copy-Item (Join-Path $Icons "flux-ide-256.png") (Join-Path $Stage "flux-ide.png") -Force

$bin = Join-Path $Stage "bin"
New-Item -ItemType Directory -Force -Path $bin | Out-Null
# 不再复制 bin/flux-ide.exe：它是缺少 resources/ 与 ffmpeg.dll 的主程序副本。
# 手工入口只保留 flux-ide.cmd，IdeLauncher 直接探测 flux-ide/VSCodium.exe。
$cmd = "@echo off`r`nsetlocal`r`nset VSCODE_DEV=`r`n`"%~dp0..\VSCodium.exe`" --locale=zh-cn %*`r`nendlocal`r`n"
Set-Content -Path (Join-Path $bin "flux-ide.cmd") -Value $cmd -Encoding ASCII
Write-Host "已写入 bin/flux-ide.cmd"

Write-Host "== 7/7 打包（固定条目顺序 / 时间戳） =="
if ($env:FLUX_IDE_SIGNING_CERT -or $env:FLUX_IDE_SIGNING_KEY) {
    Write-Host "检测到 FLUX_IDE_SIGNING_CERT / FLUX_IDE_SIGNING_KEY；当前阶段尚未实现自动签名，产物仍未签名。"
}
else {
    Write-Host "未配置签名证书，跳过签名（CI 产物未签名，仅供内测验收，不可外发）。"
}
New-Item -ItemType Directory -Force -Path $Release | Out-Null
$out = Join-Path $Release "flux-ide-$Rid.zip"
Invoke-Upstream -Arguments @("pack", "--format", "zip", "--stage", $Stage, "--out", $out)
$sums = Join-Path $Release "flux-ide-$Rid.SHA256SUMS"
Invoke-Upstream -Arguments @("sums", "--file", $out, "--out", $sums)
Write-Host "已生成 $out 与 $sums（CI 产物未签名，仅供内测验收）"
Write-Host "运行: 解压后双击 flux-ide\bin\flux-ide.cmd（或 VSCodium.exe）"
