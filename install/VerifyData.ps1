$ErrorActionPreference = 'Stop'
$polarExe = Join-Path $PSScriptRoot 'app\PolarSim.exe'
if (!(Test-Path -LiteralPath $polarExe)) { Write-Host '缺少 app\PolarSim.exe，请完整解压。' -ForegroundColor Red; exit 1 }
Write-Host '完整校验所有已提交 chunks。请先安全退出服务；也可在网页暂停所有序列后执行完整校验。'
& $polarExe --check-data --data (Join-Path $PSScriptRoot 'data')
exit $LASTEXITCODE
