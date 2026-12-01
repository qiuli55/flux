# Check source freshness without depending on Git, npm, or a global build cache.
function Test-FluxBuildRequired {
    param([string[]]$Outputs, [string[]]$Inputs)
    $oldestOutput = [DateTime]::MaxValue
    foreach ($output in $Outputs) {
        if (-not (Test-Path -LiteralPath $output -PathType Leaf)) { return $true }
        $built = (Get-Item -LiteralPath $output).LastWriteTimeUtc
        if ($built -lt $oldestOutput) { $oldestOutput = $built }
    }
    foreach ($inputPath in $Inputs) {
        if (-not (Test-Path -LiteralPath $inputPath)) { return $true }
        $item = Get-Item -LiteralPath $inputPath
        if ($item.PSIsContainer) {
            # Directory timestamps also detect file removal/rename, not just edits.
            $changed = Get-ChildItem -LiteralPath $inputPath -Recurse -Force |
                Where-Object { $_.LastWriteTimeUtc -gt $oldestOutput } |
                Select-Object -First 1
            if ($item.LastWriteTimeUtc -gt $oldestOutput -or $changed) { return $true }
        } elseif ($item.LastWriteTimeUtc -gt $oldestOutput) { return $true }
    }
    return $false
}
