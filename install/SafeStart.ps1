param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$polarExe = Join-Path $PSScriptRoot 'app\PolarSim.exe'
if (!(Test-Path -LiteralPath $polarExe)) { Write-Host '缺少 app\PolarSim.exe，请完整解压。' -ForegroundColor Red; exit 1 }
if ($NoBrowser) { & $polarExe --portable-start --no-browser }
else { & $polarExe --portable-start }
exit $LASTEXITCODE
