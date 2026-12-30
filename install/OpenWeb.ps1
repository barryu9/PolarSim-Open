$ErrorActionPreference = 'Stop'
$polarConfig = Join-Path $PSScriptRoot 'portable.json'
$polarPort = 8787
if (Test-Path -LiteralPath $polarConfig) { $polarPort = (Get-Content -LiteralPath $polarConfig -Raw -Encoding UTF8 | ConvertFrom-Json).port }
Start-Process ('http://127.0.0.1:' + $polarPort + '/')
