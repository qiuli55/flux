# 组装 Flux IDE（Windows win32-x64）：VSCodium 底座 + Flux 扩展 + 中文语言包 + 深度品牌化。
#
# 用法（在仓库根执行）:
#   pwsh scripts/build_flux_ide_win.ps1
#   $env:VSCODIUM_ARCHIVE = "D:\vscodium-win32-x64.zip"; pwsh scripts/build_flux_ide_win.ps1
#   $env:VSCODE_LANGUAGE_PACK_VSIX = "D:\langpack.vsix"; pwsh scripts/build_flux_ide_win.ps1
#
# 产物: apps/vscode-extension/release/flux-ide-win32-x64.zip（zip 根目录就是 flux-ide/）
#
# 目录契约（与 apps/desktop-avalonia/Services/IdeLauncher.cs 对齐）:
#   flux-ide/VSCodium.exe              # 保留文件名
#   flux-ide/bin/flux-ide.exe          # VSCodium.exe 的副本，IdeLauncher 直接探测
#   flux-ide/bin/flux-ide.cmd          # 手工启动入口（带 --locale=zh-cn）
#   flux-ide/resources/app/product.json # 已品牌化
#   flux-ide/extensions/               # Flux 扩展 + 中文语言包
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
$LangpackId = "MS-CEINTL.vscode-language-pack-zh-hans"
$LangpackApi = "https://open-vsx.org/api/MS-CEINTL/vscode-language-pack-zh-hans/latest"

function Fail([string]$Message) {
    Write-Error $Message
    exit 1
}

function Get-Python {
    foreach ($name in @("python", "python3", "py")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    Fail "未找到 Python；品牌化脚本 scripts/brand_flux_ide_product.py 需要 Python 3"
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
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

$archive = $env:VSCODIUM_ARCHIVE
if ($archive) {
    if (-not (Test-Path $archive)) { Fail "本地底座包不存在：$archive" }
    Write-Host "使用本地底座包: $archive"
    Expand-Archive -Path $archive -DestinationPath $Stage -Force
}
else {
    # PowerShell 变量名大小写不敏感：这里绝不能叫 $release，否则会覆盖上面的 $Release 输出目录。
    $vscodiumRelease = Invoke-RestMethod -Uri "https://api.github.com/repos/VSCodium/vscodium/releases/latest" `
        -Headers @{ "User-Agent" = "flux-ide-build" }
    $tag = $vscodiumRelease.tag_name
    if (-not $tag) { Fail "获取 VSCodium 最新版本失败，请用 VSCODIUM_ARCHIVE 指定本地包" }
    $url = "https://github.com/VSCodium/vscodium/releases/download/$tag/VSCodium-$Rid-$tag.zip"
    $zip = Join-Path $Work "vscodium-$Rid.zip"
    New-Item -ItemType Directory -Force -Path $Work | Out-Null
    Write-Host "下载 $url"
    Invoke-WebRequest -Uri $url -OutFile $zip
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
$langpack = $env:VSCODE_LANGUAGE_PACK_VSIX
if (-not $langpack) {
    $langpack = Join-Path $Work "vscode-language-pack-zh-hans.vsix"
    if (-not (Test-Path $langpack)) {
        $metaPath = Join-Path $Work "langpack.json"
        Write-Host "从 Open VSX 获取中文语言包: $LangpackId"
        try {
            Invoke-WebRequest -Uri $LangpackApi -OutFile $metaPath
        }
        catch {
            Fail "下载中文语言包元数据失败（Open VSX）：$LangpackApi；可设置 VSCODE_LANGUAGE_PACK_VSIX 指定本地 vsix"
        }
        $meta = Get-Content -Raw -Path $metaPath | ConvertFrom-Json
        $download = $meta.files.download
        if (-not $download) { Fail "Open VSX 元数据里没有中文语言包下载地址" }
        Write-Host "下载 $download"
        try {
            Invoke-WebRequest -Uri $download -OutFile $langpack
        }
        catch {
            Fail "下载中文语言包失败：$download；可设置 VSCODE_LANGUAGE_PACK_VSIX 指定本地 vsix"
        }
    }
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
$langDest = Join-Path $extensionsDir "ms-ceintl.vscode-language-pack-zh-hans-$langVersion"
if (Test-Path $langDest) { Remove-Item $langDest -Recurse -Force }
New-Item -ItemType Directory -Force -Path $langDest | Out-Null
Copy-Item -Path (Join-Path $langExtension "*") -Destination $langDest -Recurse -Force
Write-Host "已预装 Flux 扩展与中文语言包（$langVersion）"

Write-Host "== 5/7 品牌化 product.json =="
$product = Join-Path $Stage "resources/app/product.json"
if (-not (Test-Path $product)) { $product = Join-Path $Stage "product.json" }
if (-not (Test-Path $product)) { Fail "在底座里找不到 product.json" }
& $python $Brand $product --platform win32 --defaults $Defaults
if ($LASTEXITCODE -ne 0) { Fail "product.json 品牌化失败" }

Write-Host "== 6/7 替换图标并写入启动入口 =="
foreach ($dir in @((Join-Path $Stage "resources/app/resources/win32"), (Join-Path $Stage "resources/win32"))) {
    if (-not (Test-Path $dir)) { continue }
    Get-ChildItem -Path $dir -Filter *.ico -File | ForEach-Object {
        Copy-Item (Join-Path $Icons "flux-ide.ico") $_.FullName -Force
    }
    Copy-Item (Join-Path $Icons "flux-ide.ico") (Join-Path $dir "flux-ide.ico") -Force
}
Copy-Item (Join-Path $Icons "flux-ide-256.png") (Join-Path $Stage "flux-ide.png") -Force

$bin = Join-Path $Stage "bin"
New-Item -ItemType Directory -Force -Path $bin | Out-Null
Copy-Item (Join-Path $Stage "VSCodium.exe") (Join-Path $bin "flux-ide.exe") -Force
$cmd = "@echo off`r`nsetlocal`r`nset VSCODE_DEV=`r`n`"%~dp0..\VSCodium.exe`" --locale=zh-cn %*`r`nendlocal`r`n"
Set-Content -Path (Join-Path $bin "flux-ide.cmd") -Value $cmd -Encoding ASCII
Write-Host "已写入 bin/flux-ide.exe 与 bin/flux-ide.cmd"

Write-Host "== 7/7 打包 =="
New-Item -ItemType Directory -Force -Path $Release | Out-Null
$out = Join-Path $Release "flux-ide-$Rid.zip"
if (Test-Path $out) { Remove-Item $out -Force }
Compress-Archive -Path $Stage -DestinationPath $out -CompressionLevel Optimal
Write-Host "已生成 $out"
Write-Host "运行: 解压后双击 flux-ide\bin\flux-ide.cmd（或 VSCodium.exe）"
