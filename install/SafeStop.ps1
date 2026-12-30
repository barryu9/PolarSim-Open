param([switch]$NoPause, [ValidateRange(1,7200)][int]$TimeoutSeconds = 1800)
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'data\local_control.json'))) { Write-Host '服务已退出。'; exit 0 }
$polarExe = Join-Path $PSScriptRoot 'app\PolarSim.exe'
if (!(Test-Path -LiteralPath $polarExe)) { Write-Host '缺少 app\PolarSim.exe，请完整解压。' -ForegroundColor Red; exit 1 }
& $polarExe --portable-stop --stop-timeout $TimeoutSeconds
exit $LASTEXITCODE
