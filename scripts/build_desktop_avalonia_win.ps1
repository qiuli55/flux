<#
.SYNOPSIS
  构建 Flux 原生桌面客户端（Avalonia / .NET 8）Windows 可直接交付包。

.DESCRIPTION
  除 dotnet publish 的自包含产物外，还会把 Windows embeddable Python 3.11 和
  backend 一起打进输出目录，生成解压即用的绿色包：

    <输出目录>/
      Flux.Desktop.exe
      runtime/python/python.exe     ← 便携 Python 运行时（含后端依赖）
      backend/                      ← flux/、migrations/、alembic.ini、requirements.txt
      flux-ide/                     ← 可选：构建机存在 Flux IDE 产物时挂接

  产物：
    apps/desktop-avalonia/release/Flux-Desktop-win-x64.zip   （始终生成）
    apps/desktop-avalonia/release/Flux-Setup-win-x64.exe     （可选；有 iscc 且编译成功时；失败只警告）

  用法（在仓库根执行）：
    pwsh scripts/build_desktop_avalonia_win.ps1
    pwsh scripts/build_desktop_avalonia_win.ps1 -Rid win-x64 -FluxIdeDir D:\flux-ide

  说明：本脚本以 Windows 为目标，需在 Windows 上运行（CI 使用 windows-latest）。
#>
param(
    [string]$Rid = "win-x64",
    [string]$PythonVersion = "3.11.9",
    [string]$FluxIdeDir = $env:FLUX_IDE_DIR
)

$ErrorActionPreference = "Stop"

# Windows PowerShell 5.1 在部分系统上默认仍启用旧 TLS，python.org / PyPI 需要 TLS 1.2+
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
}
catch {
    # 新版 PowerShell 默认已启用 TLS 1.2，忽略即可
}

function Write-Step([string]$Message) {
    Write-Host "==> $Message"
}

function Remove-PathIfExists([string]$Path) {
    if (Test-Path -LiteralPath $Path) {
        Remove-Item -LiteralPath $Path -Recurse -Force
    }
}

if (-not $Rid.StartsWith("win", [StringComparison]::OrdinalIgnoreCase)) {
    throw "本脚本只用于 Windows 目标；当前 Rid=$Rid。"
}

switch ($Rid) {
    "win-x64" { $PyArch = "amd64" }
    "win-arm64" { $PyArch = "arm64" }
    default { throw "暂不支持为 $Rid 打便携 Python 运行时；请使用 win-x64 或 win-arm64。" }
}

$Root = Split-Path -Parent $PSScriptRoot
$App = Join-Path $Root "apps/desktop-avalonia"
$Project = Join-Path $App "Flux.Desktop.csproj"
$BackendSrc = Join-Path $Root "backend"
$Out = Join-Path $App "dist/$Rid"
$Pkg = Join-Path $App "release"
$IsccScript = Join-Path $Root "scripts/flux-desktop-win-x64.iss"

$CacheRoot = if ($env:TEMP) { $env:TEMP } else { Join-Path $Root ".cache" }
$Cache = Join-Path $CacheRoot "flux-desktop-build"
New-Item -ItemType Directory -Force -Path $Cache | Out-Null

# ---------------------------------------------------------------------------
# 1. .NET 自包含发布
# ---------------------------------------------------------------------------
Write-Step "发布 .NET 自包含产物（$Rid）"
Remove-PathIfExists $Out
& dotnet publish $Project -c Release -r $Rid --self-contained true -o $Out
if ($LASTEXITCODE -ne 0) {
    throw "dotnet publish 失败（$Rid，退出码 $LASTEXITCODE）"
}

$Exe = Join-Path $Out "Flux.Desktop.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "发布产物缺少 Flux.Desktop.exe：$Exe"
}

# Inno Setup 的 SetupIconFile 需要磁盘上的 .ico（Avalonia 的 Assets 默认内嵌在程序集里）
$IconSrc = Join-Path $App "Assets/flux-app.ico"
if (Test-Path -LiteralPath $IconSrc) {
    $IconOut = Join-Path $Out "Assets"
    New-Item -ItemType Directory -Force -Path $IconOut | Out-Null
    Copy-Item -LiteralPath $IconSrc -Destination (Join-Path $IconOut "flux-app.ico") -Force
}

# ---------------------------------------------------------------------------
# 2. Windows embeddable Python 运行时
# ---------------------------------------------------------------------------
$PyZip = Join-Path $Cache "python-$PythonVersion-embed-$PyArch.zip"
if (-not (Test-Path -LiteralPath $PyZip)) {
    $PyUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-$PyArch.zip"
    Write-Step "下载 Windows embeddable Python $PythonVersion（$PyArch）"
    try {
        Invoke-WebRequest -Uri $PyUrl -OutFile $PyZip -UseBasicParsing
    }
    catch {
        throw "下载便携 Python 失败：$PyUrl`n$($_.Exception.Message)"
    }
}

$PyDir = Join-Path $Out "runtime/python"
Remove-PathIfExists (Join-Path $Out "runtime")
New-Item -ItemType Directory -Force -Path $PyDir | Out-Null
Write-Step "解压便携 Python 到 runtime/python"
Expand-Archive -LiteralPath $PyZip -DestinationPath $PyDir -Force

$PythonExe = Join-Path $PyDir "python.exe"
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "便携 Python 解压不完整，缺少 python.exe：$PythonExe"
}

# embeddable 包默认不启用 site-packages、也不带 pip：改写 ._pth 后再装 pip
$PyTag = (($PythonVersion -split '\.')[0..1] -join '')
$Pth = Join-Path $PyDir "python$PyTag._pth"
if (-not (Test-Path -LiteralPath $Pth)) {
    throw "未找到 embeddable Python 的 $Pth，无法启用 site-packages。"
}

# 注意：存在 ._pth 时 Python 会进入 isolated 模式，忽略 PYTHONPATH。因此必须把
# 包内 backend（相对 python.exe 位于 ..\..\backend）直接写进 ._pth，否则
# uvicorn 无法 import flux。
New-Item -ItemType Directory -Force -Path (Join-Path $PyDir "Lib/site-packages") | Out-Null
@(
    "python$PyTag.zip"
    "."
    "Lib\site-packages"
    "..\..\backend"
    "import site"
) | Set-Content -LiteralPath $Pth -Encoding ASCII

# 避免构建机上已有的 PYTHONHOME / PYTHONPATH 干扰便携解释器
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$GetPip = Join-Path $Cache "get-pip.py"
if (-not (Test-Path -LiteralPath $GetPip)) {
    Write-Step "下载 get-pip.py"
    try {
        Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $GetPip -UseBasicParsing
    }
    catch {
        throw "下载 get-pip.py 失败：$($_.Exception.Message)"
    }
}

Write-Step "为便携 Python 安装 pip"
& $PythonExe -X utf8 $GetPip --no-warn-script-location --disable-pip-version-check
if ($LASTEXITCODE -ne 0) {
    throw "安装 pip 失败（退出码 $LASTEXITCODE）"
}

# 运行时依赖 = requirements.txt 去掉纯开发依赖；aiosqlite 虽列在测试段，
# 但本机 SQLite（sqlite+aiosqlite）运行时必须要有，显式保留。
$ReqSrc = Join-Path $BackendSrc "requirements.txt"
if (-not (Test-Path -LiteralPath $ReqSrc)) {
    throw "未找到后端依赖清单：$ReqSrc"
}

$DevOnly = @("pytest", "pytest-asyncio", "ruff")
$RuntimeReqs = New-Object System.Collections.Generic.List[string]
foreach ($raw in Get-Content -LiteralPath $ReqSrc) {
    $line = $raw.Trim()
    if (-not $line -or $line.StartsWith("#")) {
        continue
    }

    $name = ($line -replace '^([A-Za-z0-9_.\-]+).*$', '$1').ToLowerInvariant()
    if ($DevOnly -contains $name) {
        continue
    }

    $RuntimeReqs.Add($line)
}

if (-not ($RuntimeReqs -match '^aiosqlite')) {
    $RuntimeReqs.Add("aiosqlite")
}

$RuntimeReqFile = Join-Path $Cache "requirements-runtime-$Rid.txt"
Set-Content -LiteralPath $RuntimeReqFile -Value $RuntimeReqs.ToArray() -Encoding ASCII

Write-Step "安装后端运行时依赖（已排除 pytest / ruff 等开发依赖）"
& $PythonExe -X utf8 -m pip install --no-warn-script-location --disable-pip-version-check -r $RuntimeReqFile
if ($LASTEXITCODE -ne 0) {
    throw "安装后端运行时依赖失败（退出码 $LASTEXITCODE）"
}

Write-Step "校验便携运行时关键模块"
& $PythonExe -X utf8 -c "import fastapi, uvicorn, sqlalchemy, alembic, aiosqlite, httpx; print('portable runtime ok')"
if ($LASTEXITCODE -ne 0) {
    throw "便携运行时导入校验失败（退出码 $LASTEXITCODE）"
}

# ---------------------------------------------------------------------------
# 3. 后端源码（排除测试、缓存、本机虚拟环境与密钥文件）
# ---------------------------------------------------------------------------
Write-Step "复制 backend 运行文件"
$BackendOut = Join-Path $Out "backend"
Remove-PathIfExists $BackendOut
Copy-Item -LiteralPath $BackendSrc -Destination $BackendOut -Recurse -Force

foreach ($dir in @("tests", ".venv", "venv", ".pytest_cache", ".ruff_cache", ".mypy_cache")) {
    Remove-PathIfExists (Join-Path $BackendOut $dir)
}

Get-ChildItem -LiteralPath $BackendOut -Recurse -Directory -Filter "__pycache__" -Force |
    Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $BackendOut -Recurse -File -Force |
    Where-Object { $_.Extension -in ".pyc", ".pyo" } |
    Remove-Item -Force

foreach ($secret in @(".env", ".env.local", ".env.production", ".env.development")) {
    Remove-PathIfExists (Join-Path $BackendOut $secret)
}

if (-not (Test-Path -LiteralPath (Join-Path $BackendOut "flux/main.py"))) {
    throw "backend 复制不完整：缺少 flux/main.py。"
}
if (-not (Test-Path -LiteralPath (Join-Path $BackendOut "alembic.ini"))) {
    throw "backend 复制不完整：缺少 alembic.ini。"
}

# ---------------------------------------------------------------------------
# 4. 可选挂接 Flux IDE 产物
# ---------------------------------------------------------------------------
$IdeSource = $FluxIdeDir
if (-not $IdeSource) {
    $IdeSource = $env:FLUX_IDE_DIR
}

if ($IdeSource) {
    if (-not (Test-Path -LiteralPath $IdeSource)) {
        throw "指定的 Flux IDE 目录不存在：$IdeSource"
    }

    Write-Step "挂接 Flux IDE 产物到 flux-ide/"
    $IdeOut = Join-Path $Out "flux-ide"
    Remove-PathIfExists $IdeOut
    Copy-Item -LiteralPath $IdeSource -Destination $IdeOut -Recurse -Force
}
else {
    Write-Host "未提供 Flux IDE 产物，跳过 flux-ide/ 挂接位（可用 -FluxIdeDir 或环境变量 FLUX_IDE_DIR 指定已解压目录）。"
}

# ---------------------------------------------------------------------------
# 5. 免安装绿色压缩包（始终生成）
# ---------------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $Pkg | Out-Null
$ZipName = if ($Rid -eq "win-x64") { "Flux-Desktop-win-x64.zip" } else { "Flux-Desktop-$Rid.zip" }
$Zip = Join-Path $Pkg $ZipName
Remove-PathIfExists $Zip

Write-Step "生成免安装压缩包 $ZipName"
Compress-Archive -Path (Join-Path $Out "*") -DestinationPath $Zip -CompressionLevel Optimal -Force
if (-not (Test-Path -LiteralPath $Zip)) {
    throw "压缩包生成失败：$Zip"
}

# ---------------------------------------------------------------------------
# 6. Inno Setup 安装包（有 iscc 才生成，没有则跳过）
# ---------------------------------------------------------------------------
# 安装包是可选的：Inno Setup 缺失或编译失败都只警告，不能让已经生成好的
# 免安装压缩包连带失败（zip 才是主要交付物）。
$Setup = Join-Path $Pkg "Flux-Setup-win-x64.exe"
if ($Rid -eq "win-x64") {
    $Iscc = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if (-not $Iscc) {
        $Iscc = Get-Command iscc -ErrorAction SilentlyContinue
    }

    if (-not $Iscc) {
        Write-Host "未检测到 Inno Setup（iscc），跳过安装包生成；免安装压缩包不受影响。"
    }
    elseif (-not (Test-Path -LiteralPath $IsccScript)) {
        Write-Warning "缺少 Inno Setup 脚本：$IsccScript；跳过安装包生成，免安装压缩包不受影响。"
    }
    else {
        # 语言包随仓库携带；缺失时 .iss 会自动回退英文，这里只提示。
        $IslFile = Join-Path $Root "scripts/inno-languages/ChineseSimplified.isl"
        if (-not (Test-Path -LiteralPath $IslFile)) {
            Write-Warning "未找到简体中文语言包：$IslFile；安装包界面将回退为英文。"
        }

        # .iss 里用 FileExists 判断图标，缺失时省略 SetupIconFile；这里同样提示。
        $SetupIcon = Join-Path $Out "Assets/flux-app.ico"
        if (-not (Test-Path -LiteralPath $SetupIcon)) {
            Write-Warning "输出目录缺少安装包图标：$SetupIcon；安装包将使用默认图标。"
        }

        Write-Step "调用 Inno Setup 生成安装包（失败不影响免安装压缩包）"
        $env:FLUX_IS_SOURCE = $Out
        $env:FLUX_IS_OUTPUT = $Pkg
        $env:FLUX_IS_NAME = "Flux-Setup-win-x64"
        if (-not $env:FLUX_APP_VERSION) {
            $env:FLUX_APP_VERSION = "1.0.0"
        }

        # 先删旧产物，避免编译失败时把上一次遗留的 exe 误当成这次的成功产物。
        Remove-PathIfExists $Setup

        $IsccExit = $null
        try {
            & $Iscc.Source $IsccScript /Qp
            $IsccExit = $LASTEXITCODE
        }
        catch {
            Write-Warning "调用 Inno Setup 时出错：$($_.Exception.Message)"
        }

        if ($null -eq $IsccExit) {
            Write-Warning "Inno Setup 未能完成编译；跳过安装包，免安装压缩包不受影响。"
        }
        elseif ($IsccExit -ne 0) {
            Write-Warning "Inno Setup 编译失败（退出码 $IsccExit）；跳过安装包，免安装压缩包不受影响。"
        }
        elseif (-not (Test-Path -LiteralPath $Setup)) {
            Write-Warning "Inno Setup 未产出安装包：$Setup；跳过安装包，免安装压缩包不受影响。"
        }
        else {
            Write-Host "已生成安装包 $Setup"
        }
    }
}
else {
    Write-Host "安装包当前只配置了 win-x64，跳过 $Rid 的安装包生成。"
}

Write-Host ""
Write-Host "完成："
Write-Host "  免安装包：$Zip"
if ($Rid -eq "win-x64" -and (Test-Path -LiteralPath $Setup)) {
    Write-Host "  安装包：$Setup"
}
else {
    Write-Host "  安装包：未生成（跳过，不影响免安装包）"
}
Write-Host "  解压后双击：$Exe"
Write-Host "  已内置 runtime/python 与 backend，目标机无需预装 .NET 8 或 Python。"

# GitHub Actions 的 pwsh 包装器会在脚本结束后执行 `exit $LASTEXITCODE`。
# Inno Setup 编译失败虽已降级为警告，但 $LASTEXITCODE 仍保留非零值；显式复位，
# 确保只要免安装压缩包生成成功，整个打包步骤就判定成功。
$global:LASTEXITCODE = 0
