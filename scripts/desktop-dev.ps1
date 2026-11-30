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
function Invoke-Npm([string]$Directory, [string[]]$NpmArguments) {
    & npm --prefix $Directory @NpmArguments
    if ($LASTEXITCODE -ne 0) { throw "npm failed ($LASTEXITCODE)" }
}
if ($Task -eq 'install') {
    Invoke-Npm $desktop @('ci', '--no-audit', '--no-fund')
    Invoke-Npm $web @('ci', '--no-audit', '--no-fund')
} elseif ($Task -eq 'start') {
    Invoke-Npm $web @('run', 'build')
    Invoke-Npm $desktop @('start')
} elseif ($Task -eq 'test') {
    Invoke-Npm $desktop @('test')
    Invoke-Npm $web @('test')
} else {
    Invoke-Npm $desktop @('run', $Task)
}
