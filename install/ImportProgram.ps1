param([string]$Package)
$ErrorActionPreference = 'Stop'
if (-not $Package) {
    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    $picker.Title = 'PolarSim · Select a reviewed program ZIP'
    $picker.Filter = 'Program ZIP (*.zip)|*.zip'
    $inbox = Join-Path $PSScriptRoot 'data\exports\program-inbox'
    if (Test-Path -LiteralPath $inbox) { $picker.InitialDirectory = $inbox }
    if ($picker.ShowDialog() -ne 'OK') { exit 0 }
    $Package = $picker.FileName
}
$source = (Resolve-Path -LiteralPath $Package).Path
Write-Output $source
if (Test-Path -LiteralPath $source -PathType Leaf) { Write-Output (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash }
Write-Output '兼容性测试会以当前系统用户的权限运行第三方 Python 代码。仅测试已审阅且可信的程序。'
Write-Output 'Compatibility tests run third-party Python code with your OS permissions. Review it first.'
if ((Read-Host '确认已审阅可信源码，请输入 TRUST / Type TRUST to continue') -cne 'TRUST') { exit 1 }
$email = Read-Host '账号邮箱，旧管理员可留空 / Account email, blank for legacy admin'
$password = Read-Host '登录密码 / Password' -AsSecureString
try {
    $env:POLARSIM_IMPORT_EMAIL = $email
    $env:POLARSIM_IMPORT_PASSWORD = [System.Net.NetworkCredential]::new('', $password).Password
    & (Join-Path $PSScriptRoot 'app\PolarSim.exe') --program-import $source
    $code = $LASTEXITCODE
} finally {
    $env:POLARSIM_IMPORT_EMAIL = $null
    $env:POLARSIM_IMPORT_PASSWORD = $null
    $password.Dispose()
}
exit $code
