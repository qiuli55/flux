param(
    [ValidateSet('install', 'start', 'test', 'pack', 'package')]
    [string]$Task = 'start',
    [string]$PythonPath = '',
    [string]$GitPath = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$cache = Join-Path $repo '.cache'
$env:npm_config_cache = Join-Path $cache 'npm'
$env:ELECTRON_CACHE = Join-Path $cache 'electron'
$env:ELECTRON_BUILDER_CACHE = Join-Path $cache 'electron-builder'
$env:PIP_CACHE_DIR = Join-Path $cache 'pip'
$env:TEMP = Join-Path $cache 'tmp'
$env:TMP = $env:TEMP
$env:FLUX_DATA_DIR = Join-Path $cache 'desktop-data'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
if ($PythonPath) { $env:FLUX_PYTHON_PATH = $PythonPath }
if ($GitPath) { $env:FLUX_GIT_PATH = $GitPath }
$desktop = Join-Path $repo 'apps\desktop'
$web = Join-Path $repo 'apps\web-dashboard'
. (Join-Path $PSScriptRoot 'desktop-build-state.ps1')
function Invoke-Npm([string]$Directory, [string[]]$NpmArguments) {
    & npm --prefix $Directory @NpmArguments
    if ($LASTEXITCODE -ne 0) { throw "npm failed ($LASTEXITCODE)" }
}
if ($Task -eq 'install') {
    Invoke-Npm $desktop @('ci', '--no-audit', '--no-fund')
    Invoke-Npm $web @('ci', '--no-audit', '--no-fund')
} elseif ($Task -eq 'start') {
    $webInputs = @('src', 'public', 'index.html', 'vite.config.ts', 'tsconfig.json',
        'tsconfig.app.json', 'tsconfig.node.json', 'package.json', 'package-lock.json') |
        ForEach-Object { Join-Path $web $_ }
    $desktopInputs = @('src', 'tsconfig.json', 'package.json', 'package-lock.json') |
        ForEach-Object { Join-Path $desktop $_ }
    if (Test-FluxBuildRequired -Outputs @((Join-Path $web 'dist\index.html')) -Inputs $webInputs) {
        Invoke-Npm $web @('run', 'build')
    }
    if (Test-FluxBuildRequired -Outputs @((Join-Path $desktop 'dist\main.js'),
        (Join-Path $desktop 'dist\preload.cjs')) -Inputs $desktopInputs) {
        Invoke-Npm $desktop @('run', 'build')
    }
    $electron = Join-Path $desktop 'node_modules\.bin\electron.cmd'
    if (-not (Test-Path -LiteralPath $electron)) {
        throw 'Electron is missing. Run desktop-dev.ps1 -Task install first.'
    }
    & $electron $desktop
    if ($LASTEXITCODE -ne 0) { throw "Electron failed ($LASTEXITCODE)" }
} elseif ($Task -eq 'test') {
    Invoke-Npm $desktop @('test')
    Invoke-Npm $web @('test')
} else {
    Invoke-Npm $desktop @('run', $Task)
}
