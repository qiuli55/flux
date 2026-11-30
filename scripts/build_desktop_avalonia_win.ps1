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
    apps/desktop-avalonia/release/SHA256SUMS                 （交付包哈希清单）

  供应链：embeddable Python 与 pip 引导 wheel（pip / setuptools / wheel）的
  URL / SHA-256 钉死在 scripts/desktop_win_supply_chain.json；后端运行时依赖钉死在
  backend/requirements-win-lock.txt（pip --require-hashes）。下载与缓存复用都校验哈希。
  pip 引导不再执行 get-pip.py，也不从 pip wheel 内部直接启动 pip：先把已校验的
  pip wheel 解压到便携环境 Lib\site-packages，再用 python -m pip 离线安装。

  版本：FLUX_APP_VERSION 必须由 CI / 调用方从
  apps/mobile-controller/app/build.gradle.kts 的 versionName 读取后注入；
  缺失、空白或 1.0.0 / 1.0.0.0 占位一律失败，不再默默回退。

  用法（在仓库根执行）：
    $env:FLUX_APP_VERSION = "0.9.20"
    pwsh scripts/build_desktop_avalonia_win.ps1
    pwsh scripts/build_desktop_avalonia_win.ps1 -Rid win-x64 -FluxIdeDir D:\flux-ide
    pwsh scripts/build_desktop_avalonia_win.ps1 -SelfTest   # 只跑脚本级自检

  说明：本脚本以 Windows 为目标，需在 Windows 上运行（CI 使用 windows-latest）。
#>
param(
    [string]$Rid = "win-x64",
    [string]$PythonVersion = "3.11.9",
    [string]$FluxIdeDir = $env:FLUX_IDE_DIR,
    [switch]$SelfTest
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

# ---------------------------------------------------------------------------
# 版本号：单一版本源 = apps/mobile-controller/app/build.gradle.kts 的 versionName
# ---------------------------------------------------------------------------
function Resolve-FluxAppVersion([string]$Raw) {
    $value = if ($null -eq $Raw) { "" } else { ([string]$Raw).Trim() }
    if (-not $value) {
        throw "FLUX_APP_VERSION 未设置。请从 apps/mobile-controller/app/build.gradle.kts 的 versionName 读取后注入，禁止使用默认值。"
    }
    if ($value -eq "1.0.0" -or $value -eq "1.0.0.0") {
        throw "FLUX_APP_VERSION 不能使用 1.0.0 / 1.0.0.0 占位，必须与产品基线一致（从 build.gradle.kts 的 versionName 读取）。"
    }
    if ($value -notmatch '^\d+\.\d+\.\d+$') {
        throw "FLUX_APP_VERSION 必须是三段数字版本（例如 0.9.20），当前为：$value"
    }
    return $value
}

function Get-FileVersionFromAppVersion([string]$AppVersion) {
    return "$AppVersion.0"
}

# ---------------------------------------------------------------------------
# SHA-256：下载与缓存复用都校验
# ---------------------------------------------------------------------------
function Get-FileSha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-FileSha256([string]$Path, [string]$Expected, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "$Label 文件不存在：$Path"
    }
    if (-not $Expected) {
        throw "$Label 缺少期望 SHA-256，拒绝在未校验的情况下继续。"
    }
    $actual = Get-FileSha256 $Path
    if ($actual -ne $Expected.ToLowerInvariant()) {
        throw "$Label SHA-256 校验失败：期望 $Expected，实际 $actual（文件：$Path）"
    }
}

function Get-VerifiedDownload([string]$Url, [string]$Destination, [string]$Sha256, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Destination)) {
        Write-Step "下载 $Label"
        try {
            Invoke-WebRequest -Uri $Url -OutFile $Destination -UseBasicParsing
        }
        catch {
            throw "下载 $Label 失败：$($_.Exception.Message)"
        }
    }
    else {
        Write-Step "复用缓存 $Label（校验 SHA-256）"
    }
    Assert-FileSha256 -Path $Destination -Expected $Sha256 -Label $Label
}

# ---------------------------------------------------------------------------
# pip 引导清单校验：每个 wheel 必须是固定文件名 + 64 位十六进制 SHA-256，
# 且 URL 末段与文件名一致，避免把哈希和下载目标配错。
# ---------------------------------------------------------------------------
function Assert-WheelPin($Wheel, [string]$Label) {
    foreach ($field in @("name", "version", "filename", "url", "sha256")) {
        if (-not $Wheel -or -not $Wheel.$field) {
            throw "$Label 缺少 $field 字段，拒绝在供应链信息不完整时继续。"
        }
    }
    if (([string]$Wheel.sha256) -notmatch '^[0-9a-f]{64}$') {
        throw "$Label 的 sha256 不是 64 位小写十六进制：$($Wheel.sha256)"
    }
    if (([string]$Wheel.filename) -notmatch '\.whl$') {
        throw "$Label 的 filename 必须是 .whl：$($Wheel.filename)"
    }
    if (-not ([string]$Wheel.url).EndsWith("/" + $Wheel.filename, [StringComparison]::Ordinal)) {
        throw "$Label 的 url 与 filename 不匹配：$($Wheel.url) vs $($Wheel.filename)"
    }
}

# 生成 --require-hashes 用的引导 requirements（只含已钉死的 wheel）。
function New-PipBootstrapRequirements([object[]]$Wheels) {
    $lines = New-Object System.Collections.Generic.List[string]
    foreach ($wheel in $Wheels) {
        $lines.Add("$($wheel.name)==$($wheel.version) --hash=sha256:$($wheel.sha256)")
    }
    return $lines.ToArray()
}

# 生成 `python -m pip install` 的参数数组。
# pip 26.3 只允许通过 `python -m pip` 安装 / 修改 pip 自身；从 get-pip.py 或
# `python <wheel>/pip` 启动都会触发「To modify pip, please run ... python -m pip」
# 保护并以退出码 1 失败。因此目标环境里必须已有一个可导入的 pip。
# 用参数数组而不是拼字符串，路径含空格 / 中文时不会被拆成多个参数。
function New-PipModuleInstallArgs([string]$BootstrapDir, [string]$RequirementsPath) {
    return @(
        "-X", "utf8",
        "-m", "pip", "install",
        "--no-index",
        "--find-links", $BootstrapDir,
        "--require-hashes",
        "--no-warn-script-location",
        "--disable-pip-version-check",
        "-r", $RequirementsPath
    )
}

# 把已校验 SHA-256 的 wheel 解压到便携环境的 site-packages。
# 用便携解释器自带的 zipfile（pythonXY.zip 里）即可，不依赖构建机上的 unzip / .NET 版本。
# -I（isolated）避免把当前目录加进 sys.path，防止被同名模块劫持。
function Expand-VerifiedWheel([string]$PythonExe, [string]$WheelPath, [string]$SitePackages) {
    & $PythonExe -I -X utf8 -c "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" $WheelPath $SitePackages
    if ($LASTEXITCODE -ne 0) {
        throw "解压 wheel 失败（退出码 $LASTEXITCODE）：$WheelPath -> $SitePackages"
    }
}

# ---------------------------------------------------------------------------
# 敏感文件扫描：打包前拒绝把数据库 / 证书 / 私钥 / .env 带进交付包
# ---------------------------------------------------------------------------
function Find-SensitiveArtifacts([string]$Path) {
    $hits = New-Object System.Collections.Generic.List[string]
    if (-not (Test-Path -LiteralPath $Path)) {
        return $hits
    }

    $runtimePrefix = (Join-Path $Path "runtime") + [IO.Path]::DirectorySeparatorChar
    foreach ($pattern in @("*.db", "*.sqlite3", "*.pem", "*.key", ".env*")) {
        foreach ($file in @(Get-ChildItem -LiteralPath $Path -Recurse -Force -File -Filter $pattern -ErrorAction SilentlyContinue)) {
            # certifi 的 cacert.pem 是公开 CA 证书包，来自带哈希校验的 wheel，不是私钥。
            if ($file.Name -eq "cacert.pem" -and
                $file.FullName.StartsWith($runtimePrefix, [StringComparison]::OrdinalIgnoreCase)) {
                continue
            }
            $hits.Add($file.FullName)
        }
    }

    # data/ 只在 backend 子树里检查：site-packages 里可能有同名的普通数据目录。
    $backendOut = Join-Path $Path "backend"
    if (Test-Path -LiteralPath $backendOut) {
        foreach ($dir in @(Get-ChildItem -LiteralPath $backendOut -Recurse -Force -Directory -Filter "data" -ErrorAction SilentlyContinue)) {
            $hits.Add($dir.FullName + [IO.Path]::DirectorySeparatorChar)
        }
    }

    return $hits
}

function Assert-NoSensitiveArtifacts([string]$Path) {
    $hits = @(Find-SensitiveArtifacts -Path $Path)
    if ($hits.Count -gt 0) {
        throw ("输出目录中发现敏感文件，拒绝打包：" + [Environment]::NewLine + ($hits -join [Environment]::NewLine))
    }
}

# ---------------------------------------------------------------------------
# 版本资源断言：FileVersion / ProductVersion 必须是产品基线，不能是 1.0.0 占位
# ---------------------------------------------------------------------------
function Assert-BinaryVersion([string]$Path, [string]$AppVersion, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "${Label}不存在：$Path"
    }

    $expectedFile = Get-FileVersionFromAppVersion $AppVersion
    $info = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    $fileVersion = if ($null -eq $info.FileVersion) { "" } else { $info.FileVersion.Trim() }
    $productVersion = if ($null -eq $info.ProductVersion) { "" } else { $info.ProductVersion.Trim() }

    if ($fileVersion -eq "" -or $fileVersion -eq "1.0.0" -or $fileVersion -eq "1.0.0.0") {
        throw "${Label} FileVersion 是占位值（${fileVersion}），未注入产品基线 $expectedFile：$Path"
    }
    if ($fileVersion -ne $expectedFile) {
        throw "${Label} FileVersion 未对齐基线：期望 $expectedFile，实际 ${fileVersion}：$Path"
    }
    if ($productVersion -eq "" -or $productVersion -eq "1.0.0" -or $productVersion -eq "1.0.0.0") {
        throw "${Label} ProductVersion 是占位值（${productVersion}），未注入产品基线 $AppVersion：$Path"
    }
    if (-not $productVersion.StartsWith($AppVersion, [StringComparison]::Ordinal)) {
        throw "${Label} ProductVersion 未对齐基线：期望以 $AppVersion 开头，实际 ${productVersion}：$Path"
    }
}

# ---------------------------------------------------------------------------
# 自检（可在 Windows CI 上跑，不依赖网络 / dotnet / iscc）
# ---------------------------------------------------------------------------
function Test-Throws([scriptblock]$Block) {
    try {
        & $Block | Out-Null
        return $false
    }
    catch {
        return $true
    }
}

function Assert-SelfTest([bool]$Condition, [string]$Name) {
    if (-not $Condition) {
        throw "自检失败：$Name"
    }
}

function Invoke-SelfTest {
    Write-Step "打包脚本自检（版本号、SHA-256 与敏感文件扫描）"

    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion $null }) "缺失版本必须失败"
    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion "" }) "空白版本必须失败"
    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion "   " }) "全空白版本必须失败"
    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion "1.0.0" }) "1.0.0 占位必须失败"
    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion "1.0.0.0" }) "1.0.0.0 占位必须失败"
    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion "0.9" }) "两段版本必须失败"
    Assert-SelfTest (Test-Throws { Resolve-FluxAppVersion "v0.9.20" }) "带前缀版本必须失败"
    Assert-SelfTest ((Resolve-FluxAppVersion " 0.9.20 ") -eq "0.9.20") "0.9.20 应通过并去除空白"
    Assert-SelfTest ((Get-FileVersionFromAppVersion "0.9.20") -eq "0.9.20.0") "文件版本必须是四段"

    $dirty = Join-Path ([IO.Path]::GetTempPath()) ("flux-selftest-dirty-" + [Guid]::NewGuid().ToString("N"))
    $clean = Join-Path ([IO.Path]::GetTempPath()) ("flux-selftest-clean-" + [Guid]::NewGuid().ToString("N"))
    try {
        New-Item -ItemType Directory -Force -Path $dirty | Out-Null
        Set-Content -LiteralPath (Join-Path $dirty "test-leak.db") -Value "fixture-only"
        Set-Content -LiteralPath (Join-Path $dirty ".env") -Value "FLUX_FAKE=fixture-only"
        Assert-SelfTest (Test-Throws { Assert-NoSensitiveArtifacts -Path $dirty }) "夹带 .db / .env 必须被拦截"

        New-Item -ItemType Directory -Force -Path $clean | Out-Null
        Set-Content -LiteralPath (Join-Path $clean "readme.txt") -Value "ok"
        Assert-SelfTest (-not (Test-Throws { Assert-NoSensitiveArtifacts -Path $clean })) "干净目录应通过扫描"

        # SHA-256 校验：正确哈希通过，篡改后必须失败（下载与缓存复用都走这条路径）。
        $hashFile = Join-Path $clean "hash-fixture.txt"
        Set-Content -LiteralPath $hashFile -Value "fixture"
        $expectedHash = Get-FileSha256 $hashFile
        Assert-SelfTest (-not (Test-Throws { Assert-FileSha256 -Path $hashFile -Expected $expectedHash -Label "夹具" })) "正确 SHA-256 应通过"
        Set-Content -LiteralPath $hashFile -Value "tampered"
        Assert-SelfTest (Test-Throws { Assert-FileSha256 -Path $hashFile -Expected $expectedHash -Label "夹具" }) "被篡改文件必须校验失败"

        # pip 引导：供应链清单必须都是固定版本 wheel + 官方 SHA-256，且能生成哈希 requirements。
        $supplyFile = Join-Path $PSScriptRoot "desktop_win_supply_chain.json"
        $supply = Get-Content -LiteralPath $supplyFile -Raw | ConvertFrom-Json
        Assert-SelfTest ($null -ne $supply.pip_bootstrap) "供应链锁缺少 pip_bootstrap 段"
        $bootstrapWheels = @($supply.pip_bootstrap.wheels)
        Assert-SelfTest ($bootstrapWheels.Count -ge 3) "pip 引导至少需要 pip / setuptools / wheel 三个 wheel"
        foreach ($wheel in $bootstrapWheels) {
            Assert-SelfTest (-not (Test-Throws { Assert-WheelPin -Wheel $wheel -Label $wheel.name })) "供应链 wheel 钉死信息应合法：$($wheel.name)"
        }
        Assert-SelfTest (@($bootstrapWheels | Where-Object { $_.name -eq "pip" }).Count -eq 1) "pip 引导必须且只能有一个 pip wheel"
        $reqLines = @(New-PipBootstrapRequirements -Wheels $bootstrapWheels)
        Assert-SelfTest ($reqLines.Count -eq $bootstrapWheels.Count) "引导 requirements 行数应与 wheel 数一致"
        Assert-SelfTest (@($reqLines | Where-Object { $_ -match '^pip==\S+ --hash=sha256:[0-9a-f]{64}$' }).Count -eq 1) "引导 requirements 的 pip 行必须带 SHA-256"

        # pip 26.3 只允许 `python -m pip` 修改 pip；安装阶段必须走 -m pip，且路径按单参数传递。
        $bootstrapDirWithSpaces = Join-Path ([IO.Path]::GetTempPath()) "flux bootstrap 中文 目录"
        $installArgs = @(New-PipModuleInstallArgs -BootstrapDir $bootstrapDirWithSpaces -RequirementsPath (Join-Path $bootstrapDirWithSpaces "req.txt"))
        Assert-SelfTest ($installArgs[0] -eq "-X" -and $installArgs[1] -eq "utf8") "引导安装必须显式 UTF-8"
        Assert-SelfTest ($installArgs[2] -eq "-m" -and $installArgs[3] -eq "pip" -and $installArgs[4] -eq "install") "引导安装必须用 python -m pip"
        Assert-SelfTest ($installArgs -contains "--require-hashes") "引导安装必须启用 --require-hashes"
        Assert-SelfTest (@($installArgs | Where-Object { $_ -eq $bootstrapDirWithSpaces }).Count -eq 1) "含空格 / 中文的目录必须作为单个参数传递"
        Assert-SelfTest (-not (@($installArgs | Where-Object { $_ -match '[\\/]pip$' }).Count)) "引导安装不得再从 wheel 内部直接启动 pip"
        Assert-SelfTest (Test-Throws { Assert-WheelPin -Wheel ([pscustomobject]@{ name = "x"; version = "1"; filename = "x.whl"; url = "https://e/x.whl"; sha256 = "abc" }) -Label "坏哈希" }) "短哈希必须被拒绝"
        Assert-SelfTest (Test-Throws { Assert-WheelPin -Wheel ([pscustomobject]@{ name = "x"; version = "1"; filename = "x.tar.gz"; url = "https://e/x.tar.gz"; sha256 = ("a" * 64) }) -Label "非 wheel" }) "非 .whl 必须被拒绝"
        Assert-SelfTest (Test-Throws { Assert-WheelPin -Wheel ([pscustomobject]@{ name = "x"; version = "1"; filename = "x.whl"; url = "https://e/y.whl"; sha256 = ("a" * 64) }) -Label "url 不匹配" }) "url 与 filename 不一致必须被拒绝"
    }
    finally {
        Remove-PathIfExists $dirty
        Remove-PathIfExists $clean
    }

    Write-Host "自检通过：版本号拒绝规则、SHA-256 校验、pip 引导清单与敏感文件扫描均符合预期。"
}

if ($SelfTest) {
    Invoke-SelfTest
    exit 0
}

if (-not $Rid.StartsWith("win", [StringComparison]::OrdinalIgnoreCase)) {
    throw "本脚本只用于 Windows 目标；当前 Rid=$Rid。"
}

# 供应链锁只覆盖 win-x64（amd64 轮子与 embeddable zip）。其它架构没有已核实的哈希，
# 宁可失败也不要无校验地打包。
if ($Rid -ne "win-x64") {
    throw "当前供应链锁（scripts/desktop_win_supply_chain.json / backend/requirements-win-lock.txt）只覆盖 win-x64；拒绝为 $Rid 做无哈希校验的打包。"
}

$Root = Split-Path -Parent $PSScriptRoot
$App = Join-Path $Root "apps/desktop-avalonia"
$Project = Join-Path $App "Flux.Desktop.csproj"
$BackendSrc = Join-Path $Root "backend"
$Out = Join-Path $App "dist/$Rid"
$Pkg = Join-Path $App "release"
$IsccScript = Join-Path $Root "scripts/flux-desktop-win-x64.iss"
$SupplyChainFile = Join-Path $Root "scripts/desktop_win_supply_chain.json"
$RuntimeLockFile = Join-Path $Root "backend/requirements-win-lock.txt"

if (-not (Test-Path -LiteralPath $SupplyChainFile)) {
    throw "缺少供应链锁文件：$SupplyChainFile"
}
if (-not (Test-Path -LiteralPath $RuntimeLockFile)) {
    throw "缺少 Windows 运行时依赖锁定文件：$RuntimeLockFile"
}

$SupplyChain = Get-Content -LiteralPath $SupplyChainFile -Raw | ConvertFrom-Json
$PyPin = $SupplyChain.python

if ($PyPin.version -ne $PythonVersion) {
    throw "便携 Python 版本与供应链锁不一致：参数 $PythonVersion，锁文件 $($PyPin.version)。"
}

$AppVersion = Resolve-FluxAppVersion $env:FLUX_APP_VERSION
$FileVersion = Get-FileVersionFromAppVersion $AppVersion
# 让 dotnet / Inno 都读到同一颗规范化后的版本号。
$env:FLUX_APP_VERSION = $AppVersion
Write-Step "产品版本基线：$AppVersion（文件版本 $FileVersion）"

$CacheRoot = if ($env:TEMP) { $env:TEMP } else { Join-Path $Root ".cache" }
$Cache = Join-Path $CacheRoot "flux-desktop-build"
New-Item -ItemType Directory -Force -Path $Cache | Out-Null

# ---------------------------------------------------------------------------
# 1. .NET 自包含发布
# ---------------------------------------------------------------------------
Write-Step "发布 .NET 自包含产物（$Rid，版本 $AppVersion）"
Remove-PathIfExists $Out

# app.manifest 的 assemblyIdentity 版本也要跟随产品基线，避免以后漂移。
# 在缓存里生成一份带正确版本的副本，交给 MSBuild，不改仓库里的模板文件。
$ManifestTemplate = Join-Path $App "app.manifest"
if (-not (Test-Path -LiteralPath $ManifestTemplate)) {
    throw "缺少应用清单：$ManifestTemplate"
}
$ManifestForBuild = Join-Path $Cache "app.manifest.$AppVersion"
$ManifestContent = Get-Content -LiteralPath $ManifestTemplate -Raw
if ($ManifestContent -notmatch '<assemblyIdentity\s+version="[^"]*"') {
    throw "app.manifest 中未找到 assemblyIdentity version，无法写入 $FileVersion：$ManifestTemplate"
}
$ManifestUpdated = [regex]::Replace(
    $ManifestContent,
    '<assemblyIdentity\s+version="[^"]*"',
    "<assemblyIdentity version=`"$FileVersion`"")
Set-Content -LiteralPath $ManifestForBuild -Value $ManifestUpdated -Encoding UTF8

$PublishArgs = @(
    "publish", $Project, "-c", "Release", "-r", $Rid, "--self-contained", "true", "-o", $Out,
    "-p:Version=$AppVersion",
    "-p:FileVersion=$FileVersion",
    "-p:AssemblyVersion=$FileVersion",
    "-p:InformationalVersion=$AppVersion",
    "-p:IncludeSourceRevisionInInformationalVersion=false",
    "-p:ApplicationManifest=$ManifestForBuild"
)
& dotnet @PublishArgs
if ($LASTEXITCODE -ne 0) {
    throw "dotnet publish 失败（$Rid，退出码 $LASTEXITCODE）"
}

$Exe = Join-Path $Out "Flux.Desktop.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "发布产物缺少 Flux.Desktop.exe：$Exe"
}

Write-Step "校验 Flux.Desktop.exe 版本资源"
Assert-BinaryVersion -Path $Exe -AppVersion $AppVersion -Label "Flux.Desktop.exe"

# 主交付包不带调试符号与 dump 工具（需要符号时另行归档）。
foreach ($unwanted in @("createdump.exe")) {
    Remove-PathIfExists (Join-Path $Out $unwanted)
}
Get-ChildItem -LiteralPath $Out -Recurse -File -Filter "*.pdb" -ErrorAction SilentlyContinue |
    Remove-Item -Force

# Inno Setup 的 SetupIconFile 需要磁盘上的 .ico（Avalonia 的 Assets 默认内嵌在程序集里）
$IconSrc = Join-Path $App "Assets/flux-app.ico"
if (Test-Path -LiteralPath $IconSrc) {
    $IconOut = Join-Path $Out "Assets"
    New-Item -ItemType Directory -Force -Path $IconOut | Out-Null
    Copy-Item -LiteralPath $IconSrc -Destination (Join-Path $IconOut "flux-app.ico") -Force
}

# ---------------------------------------------------------------------------
# 2. Windows embeddable Python 运行时（URL + SHA-256 已钉死）
# ---------------------------------------------------------------------------
$PyZip = Join-Path $Cache "python-$PythonVersion-embed-$($PyPin.arch).zip"
Get-VerifiedDownload -Url $PyPin.url -Destination $PyZip -Sha256 $PyPin.sha256 -Label "Windows embeddable Python $PythonVersion（$($PyPin.arch)）"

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

# 便携 Python 出厂不带 pip。get-pip.py（tag 26.3）在 Windows embeddable 上会触发
# pip 26.3 的「请用 python -m pip 修改 pip」保护而以退出码 1 失败，因此改为：
# 下载固定版本的 pip / setuptools / wheel wheel（PyPI 官方 SHA-256 钉死），
# 先把已校验的 pip wheel 解压到 site-packages，再用 python -m pip 离线安装。
# 全程不执行 get-pip.py、不联网。
$BootstrapPin = $SupplyChain.pip_bootstrap
if ($null -eq $BootstrapPin -or $null -eq $BootstrapPin.wheels) {
    throw "供应链锁缺少 pip_bootstrap.wheels，无法为便携 Python 引导 pip。"
}
$BootstrapWheels = @($BootstrapPin.wheels)
if ($BootstrapWheels.Count -eq 0) {
    throw "供应链锁的 pip_bootstrap.wheels 为空，无法为便携 Python 引导 pip。"
}
foreach ($wheel in $BootstrapWheels) {
    Assert-WheelPin -Wheel $wheel -Label "pip_bootstrap wheel $($wheel.name)"
}
$PipWheelPin = @($BootstrapWheels | Where-Object { $_.name -eq "pip" })
if ($PipWheelPin.Count -ne 1) {
    throw "供应链锁的 pip_bootstrap.wheels 必须且只能包含一个 pip wheel，当前 $($PipWheelPin.Count) 个。"
}
$PipWheelPin = $PipWheelPin[0]

$BootstrapDir = Join-Path $Cache "pip-bootstrap"
New-Item -ItemType Directory -Force -Path $BootstrapDir | Out-Null
foreach ($wheel in $BootstrapWheels) {
    $target = Join-Path $BootstrapDir $wheel.filename
    Get-VerifiedDownload -Url $wheel.url -Destination $target -Sha256 $wheel.sha256 -Label "pip 引导 wheel $($wheel.filename)"
}

$BootstrapReq = Join-Path $Cache "pip-bootstrap-requirements.txt"
Set-Content -LiteralPath $BootstrapReq -Value (New-PipBootstrapRequirements -Wheels $BootstrapWheels) -Encoding ASCII

$PipWheel = Join-Path $BootstrapDir $PipWheelPin.filename
Write-Step "为便携 Python 离线引导 pip / setuptools / wheel（固定版本 + SHA-256）"
# pip 26.3 的保护规则是「只要不是 `python -m pip`，就不允许安装 / 修改 pip」，
# 与是否从 get-pip.py 启动无关：`python <wheel>/pip install ...` 同样会报
# 「To modify pip, please run the following command: ... -m pip install ...」。
# 而目标环境此时还没有 site-packages 里的 pip，不能直接 `-m pip`，因此先手工把
# **已校验 SHA-256** 的 pip wheel 解压进 Lib\site-packages，让 `-m pip` 能导入它，
# 再用 pip 以 --require-hashes 把 pip（连同 setuptools / wheel）装到最终位置。
$SitePackages = Join-Path $PyDir "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null

Write-Step "解压已校验的 pip wheel 到便携环境 site-packages（供 python -m pip 引导）"
# 下载阶段已校验过；这里再校验一次，确保解压的就是钉死哈希的那个文件。
Assert-FileSha256 -Path $PipWheel -Expected $PipWheelPin.sha256 -Label "pip 引导 wheel（解压前复核）"
Expand-VerifiedWheel -PythonExe $PythonExe -WheelPath $PipWheel -SitePackages $SitePackages

# 此时 ._pth 已包含 Lib\site-packages 与 import site，`-m pip` 能找到刚解压的 pip；
# 由 pip 自己安装 pip 属于官方支持路径，不再触发 26.3 的保护错误。
Write-Step "用 python -m pip 离线安装 pip / setuptools / wheel（固定版本 + SHA-256）"
$BootstrapInstallArgs = New-PipModuleInstallArgs -BootstrapDir $BootstrapDir -RequirementsPath $BootstrapReq
& $PythonExe @BootstrapInstallArgs
if ($LASTEXITCODE -ne 0) {
    throw "安装 pip 引导 wheel 失败（退出码 $LASTEXITCODE）"
}

Write-Step "校验便携 Python 的 pip 可用"
& $PythonExe -X utf8 -m pip --version
if ($LASTEXITCODE -ne 0) {
    throw "便携 Python 的 pip 不可用（退出码 $LASTEXITCODE）"
}

Write-Step "安装后端运行时依赖（--require-hashes，Windows 锁定清单）"
& $PythonExe -X utf8 -m pip install --require-hashes --no-warn-script-location --disable-pip-version-check -r $RuntimeLockFile
if ($LASTEXITCODE -ne 0) {
    throw "安装后端运行时依赖失败（退出码 $LASTEXITCODE）"
}

Write-Step "校验便携运行时关键模块"
& $PythonExe -X utf8 -c "import fastapi, uvicorn, sqlalchemy, alembic, aiosqlite, httpx; print('portable runtime ok')"
if ($LASTEXITCODE -ne 0) {
    throw "便携运行时导入校验失败（退出码 $LASTEXITCODE）"
}

# ---------------------------------------------------------------------------
# 3. 后端源码（显式白名单复制，不带 tests / 依环境 / 缓存 / 密钥）
# ---------------------------------------------------------------------------
Write-Step "复制 backend 运行文件（白名单）"
$BackendOut = Join-Path $Out "backend"
Remove-PathIfExists $BackendOut
New-Item -ItemType Directory -Force -Path $BackendOut | Out-Null

foreach ($relative in @("flux", "migrations", "alembic.ini", "requirements.txt")) {
    $source = Join-Path $BackendSrc $relative
    if (-not (Test-Path -LiteralPath $source)) {
        throw "backend 缺少运行必需项：$source"
    }
    Copy-Item -LiteralPath $source -Destination (Join-Path $BackendOut $relative) -Recurse -Force
}

Get-ChildItem -LiteralPath $BackendOut -Recurse -Directory -Filter "__pycache__" -Force -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $BackendOut -Recurse -File -Force -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in ".pyc", ".pyo" } |
    Remove-Item -Force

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
# 5. 打包前敏感文件扫描
# ---------------------------------------------------------------------------
Write-Step "扫描输出目录中的敏感文件"
Assert-NoSensitiveArtifacts -Path $Out

# ---------------------------------------------------------------------------
# 6. 免安装绿色压缩包（始终生成）
# ---------------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $Pkg | Out-Null
$ZipName = "Flux-Desktop-win-x64.zip"
$Zip = Join-Path $Pkg $ZipName
Remove-PathIfExists $Zip

Write-Step "生成免安装压缩包 $ZipName"
Compress-Archive -Path (Join-Path $Out "*") -DestinationPath $Zip -CompressionLevel Optimal -Force
if (-not (Test-Path -LiteralPath $Zip)) {
    throw "压缩包生成失败：$Zip"
}

# ---------------------------------------------------------------------------
# 7. Inno Setup 安装包（有 iscc 才生成，没有则跳过）
# ---------------------------------------------------------------------------
# 安装包是可选的：Inno Setup 缺失或编译失败都只警告，不能让已经生成好的
# 免安装压缩包连带失败（zip 才是主要交付物）。
$Setup = Join-Path $Pkg "Flux-Setup-win-x64.exe"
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
        Write-Step "校验安装包版本资源"
        Assert-BinaryVersion -Path $Setup -AppVersion $AppVersion -Label "Flux-Setup-win-x64.exe"
        Write-Host "已生成安装包 $Setup"
    }
}

# ---------------------------------------------------------------------------
# 8. 交付包 SHA256SUMS（标准 sha256sum 格式：哈希  文件名）
# ---------------------------------------------------------------------------
$Artifacts = New-Object System.Collections.Generic.List[string]
$Artifacts.Add($ZipName)
if (Test-Path -LiteralPath $Setup) {
    $Artifacts.Add("Flux-Setup-win-x64.exe")
}

$SumsLines = New-Object System.Collections.Generic.List[string]
foreach ($name in $Artifacts) {
    $path = Join-Path $Pkg $name
    $SumsLines.Add("$(Get-FileSha256 $path)  $name")
}
Set-Content -LiteralPath (Join-Path $Pkg "SHA256SUMS") -Value $SumsLines.ToArray() -Encoding ASCII
Write-Host "已生成 SHA256SUMS：$(Join-Path $Pkg 'SHA256SUMS')"

Write-Host ""
Write-Host "完成："
Write-Host "  免安装包：$Zip"
if (Test-Path -LiteralPath $Setup) {
    Write-Host "  安装包：$Setup"
}
else {
    Write-Host "  安装包：未生成（跳过，不影响免安装包）"
}
Write-Host "  哈希清单：$(Join-Path $Pkg 'SHA256SUMS')"
Write-Host "  解压后双击：$Exe（版本 $AppVersion）"
Write-Host "  已内置 runtime/python 与 backend，目标机无需预装 .NET 8 或 Python。"

# GitHub Actions 的 pwsh 包装器会在脚本结束后执行 `exit $LASTEXITCODE`。
# Inno Setup 编译失败虽已降级为警告，但 $LASTEXITCODE 仍保留非零值；显式复位，
# 确保只要免安装压缩包生成成功，整个打包步骤就判定成功。
$global:LASTEXITCODE = 0
