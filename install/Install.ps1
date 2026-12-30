param([string]$UpgradeZip = '', [ValidateRange(1024,65535)][int]$Port = 8787,
      [ValidateSet('127.0.0.1','0.0.0.0')][string]$ListenAddress = '127.0.0.1',
      [switch]$NoStart, [switch]$DryRun, [string]$TargetDirectory = '')
$ErrorActionPreference = 'Stop'
$polarRoot = [IO.Path]::GetFullPath($(if ($TargetDirectory) { $TargetDirectory } else { $PSScriptRoot })).TrimEnd('\')
$polarStage = $null
$polarTranscript = $false
$polarSavedFiles = @()
$polarNewFiles = @()
$polarAppReplaced = $false
function Get-PolarHash([string]$Path) {
    $algorithm=[Security.Cryptography.SHA256]::Create()
    $stream=[IO.File]::OpenRead($Path)
    try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-','').ToLowerInvariant() }
    finally { $stream.Dispose();$algorithm.Dispose() }
}
try {
    Start-Transcript -LiteralPath (Join-Path $polarRoot 'installation.log') -Append | Out-Null
    $polarTranscript = $true
    Write-Host ('便携版安装 / 升级，当前目录：' + $polarRoot) -ForegroundColor Cyan
    if (![Environment]::Is64BitProcess) { throw '请使用 64 位 PowerShell，通过 Install.cmd 启动。' }
    if (!$UpgradeZip -and !(Test-Path -LiteralPath (Join-Path $polarRoot 'app\PolarSim.exe'))) { throw '缺少 app\PolarSim.exe，请先完整解压。' }
    if ($DryRun) {
        @{directory=$polarRoot;data=(Join-Path $polarRoot 'data');upgrade=$UpgradeZip;port=$Port;host=$ListenAddress} | ConvertTo-Json
        exit 0
    }
    if ($UpgradeZip) {
        Write-Host '[1/4] 检查升级包（通过后才停止服务）'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $polarStage = Join-Path $polarRoot ('.u_' + [Guid]::NewGuid().ToString('N').Substring(0,8))
        [void](New-Item -ItemType Directory -Path $polarStage)
        $polarArchive = [IO.Compression.ZipFile]::OpenRead([IO.Path]::GetFullPath($UpgradeZip))
        try {
            $polarSeen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
            $polarArchiveRoot = $null
            foreach ($entry in $polarArchive.Entries) {
                $entryPath = $entry.FullName.Replace('/', '\')
                $parts = $entryPath.Split('\')
                if ($parts.Length -lt 2 -or $parts[0] -notmatch '^PolarSim(-v\d+\.\d+\.\d+)?-Portable-Windows-x64$' -or $parts -contains '..' -or $entryPath.Contains(':')) { throw '升级包目录无效。' }
                if (!$polarArchiveRoot) { $polarArchiveRoot=$parts[0] }
                if ($parts[0] -ne $polarArchiveRoot) { throw '升级包包含多个根目录。' }
                if ($parts[1] -in @('data','portable.json','installation.log','updates','versions') -or !$polarSeen.Add($entryPath)) { throw '升级包包含用户数据或重复文件，拒绝覆盖。' }
                # Strip the ZIP root to keep native DLL paths short during self-test.
                $polarRelative = $parts[1..($parts.Length-1)] -join '\'
                $target = [IO.Path]::GetFullPath((Join-Path $polarStage $polarRelative))
                if (!$target.StartsWith($polarStage + '\',[StringComparison]::OrdinalIgnoreCase)) { throw '升级路径越界。' }
                if ($entry.Name) {
                    [void](New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($target)) -Force)
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$target,$false)
                }
            }
        } finally { $polarArchive.Dispose() }
        $polarPayload = $polarStage
        $polarNewVersion = Get-Content -LiteralPath (Join-Path $polarPayload 'VERSION.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        $polarOldVersion = '1.0.0'
        if (Test-Path -LiteralPath (Join-Path $polarRoot 'VERSION.json')) { $polarOldVersion=(Get-Content -LiteralPath (Join-Path $polarRoot 'VERSION.json') -Raw -Encoding UTF8 | ConvertFrom-Json).version }
        if ($polarNewVersion.app -ne 'polar-simulation-manager' -or [version]$polarNewVersion.version -le [version]$polarOldVersion) { throw ('更新包必须比当前 '+$polarOldVersion+' 新。') }
        $polarManifest=Get-Content -LiteralPath (Join-Path $polarPayload 'PACKAGE_SHA256.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        $polarManifestNames = @($polarManifest.PSObject.Properties.Name)
        $polarActualNames = @(Get-ChildItem -LiteralPath $polarPayload -File -Recurse | ForEach-Object { $_.FullName.Substring($polarPayload.Length+1).Replace('\','/') } | Where-Object { $_ -ne 'PACKAGE_SHA256.json' })
        if (@(Compare-Object $polarManifestNames $polarActualNames).Count) { throw '更新文件与清单不一致。' }
        foreach ($property in $polarManifest.PSObject.Properties) {
            $polarCheckPath=Join-Path $polarPayload $property.Name
            if (!(Test-Path -LiteralPath $polarCheckPath) -or (Get-PolarHash $polarCheckPath) -ne $property.Value) { throw ('更新文件校验失败：'+$property.Name) }
        }
        $validation = Get-Content -LiteralPath (Join-Path $polarPayload 'VALIDATION.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        $payloadExe = Join-Path $polarPayload 'app\PolarSim.exe'
        $hashAlgorithm = [Security.Cryptography.SHA256]::Create()
        $hashStream = [IO.File]::OpenRead($payloadExe)
        try { $payloadHash = [BitConverter]::ToString($hashAlgorithm.ComputeHash($hashStream)).Replace('-','').ToLowerInvariant() }
        finally { $hashStream.Dispose(); $hashAlgorithm.Dispose() }
        if ($payloadHash -ne $validation.executable_sha256) { throw '升级程序哈希校验失败。' }
        & $payloadExe --self-test
        if ($LASTEXITCODE -ne 0) { throw '升级程序 SCL 自检失败，当前程序未替换。' }
        $polarExecutableVersion = & $payloadExe --version
        if ($LASTEXITCODE -ne 0 -or $polarExecutableVersion.Trim() -ne $polarNewVersion.version) { throw '程序版本与更新包版本不一致。' }
        & (Join-Path $polarRoot 'SafeStop.ps1') -NoPause
        if ($LASTEXITCODE -ne 0) { throw '安全退出尚未完成，取消升级。' }
        Write-Host '[2/4] 替换程序文件；data 和 portable.json 保留'
        $oldApp = Join-Path $polarRoot 'app'
        $polarVersionHistory=Join-Path $polarRoot ('versions\v'+$polarOldVersion+'_'+[Guid]::NewGuid().ToString('N'))
        [void](New-Item -ItemType Directory -Path $polarVersionHistory)
        $savedApp = Join-Path $polarVersionHistory 'app'
        foreach ($item in Get-ChildItem -LiteralPath $polarPayload) {
            if ($item.Name -eq 'app') { continue }
            $existing = Join-Path $polarRoot $item.Name
            if (Test-Path -LiteralPath $existing) {
                Copy-Item -LiteralPath $existing -Destination $polarVersionHistory -Recurse
                $polarSavedFiles += $item.Name
            } else { $polarNewFiles += $item.Name }
        }
        if ([IO.Path]::GetFullPath($oldApp) -ne ($polarRoot + '\app')) { throw '应用目录校验失败。' }
        if (Test-Path -LiteralPath $oldApp) { Move-Item -LiteralPath $oldApp -Destination $savedApp }
        try { Move-Item -LiteralPath (Join-Path $polarPayload 'app') -Destination $oldApp; $polarAppReplaced=$true }
        catch { if (Test-Path -LiteralPath $savedApp) { Move-Item -LiteralPath $savedApp -Destination $oldApp }; throw }
        foreach ($item in Get-ChildItem -LiteralPath $polarPayload) { Copy-Item -LiteralPath $item.FullName -Destination $polarRoot -Recurse -Force }
    }
    Write-Host '[3/4] 验证内置运行环境'
    $polarExe = Join-Path $polarRoot 'app\PolarSim.exe'
    if (!(Test-Path -LiteralPath $polarExe)) { throw '缺少 app\PolarSim.exe，请先完整解压。' }
    & $polarExe --self-test
    if ($LASTEXITCODE -ne 0) {
        $redist = Join-Path $polarRoot 'prerequisites\vc_redist.x64.exe'
        if (!(Test-Path -LiteralPath $redist)) { throw '程序自检失败，且缺少 VC++ 运行库。请查看以上错误。' }
        $signature = Get-AuthenticodeSignature -LiteralPath $redist
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Microsoft Corporation') { throw 'VC++ 运行库签名校验失败。' }
        Write-Host '安装 Microsoft VC++ 运行库（如需管理员权限，Windows 将提示）。'
        $runtime = Start-Process -FilePath $redist -ArgumentList '/install /quiet /norestart' -Verb RunAs -WindowStyle Hidden -Wait -PassThru
        if ($runtime.ExitCode -notin @(0,1638,3010)) { throw ('VC++ 安装失败：' + $runtime.ExitCode) }
        & $polarExe --self-test
        if ($LASTEXITCODE -ne 0) { throw '运行库安装后自检仍失败，请查看日志。' }
    }
    $configPath = Join-Path $polarRoot 'portable.json'
    if (!(Test-Path -LiteralPath $configPath)) {
        @{port=$Port;host=$ListenAddress} | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding UTF8
    }
    Write-Host '[4/4] 安装完成；数据始终在当前目录的 data 中'
    if (!$NoStart) {
        if ($UpgradeZip) { & (Join-Path $polarRoot 'SafeStart.ps1') -NoBrowser }
        else { & (Join-Path $polarRoot 'SafeStart.ps1') }
        if ($LASTEXITCODE -ne 0) { throw '安全启动失败，请检查 data\logs。' }
    }
    exit 0
} catch {
    if ($polarAppReplaced -and (Test-Path -LiteralPath $savedApp)) {
        Write-Host '升级未完成，恢复保留的程序和入口文件；仿真数据不变。' -ForegroundColor Yellow
        try {
            # Preserve the failed payload for diagnosis; no recursive deletion of applications.
            Move-Item -LiteralPath $oldApp -Destination (Join-Path $polarVersionHistory 'failed-app')
            Move-Item -LiteralPath $savedApp -Destination $oldApp
            foreach ($name in $polarSavedFiles) { Copy-Item -LiteralPath (Join-Path $polarVersionHistory $name) -Destination $polarRoot -Recurse -Force }
            foreach ($name in $polarNewFiles) {
                $newPath=[IO.Path]::GetFullPath((Join-Path $polarRoot $name))
                if ($newPath.StartsWith($polarRoot+'\',[StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $newPath)) { Move-Item -LiteralPath $newPath -Destination (Join-Path $polarVersionHistory ('failed-'+$name)) }
            }
        } catch { Write-Host ('自动恢复未完成，原程序保留在：'+$polarVersionHistory+'；'+$_.Exception.Message) -ForegroundColor Red }
    }
    Write-Host ('安装 / 升级失败：' + $_.Exception.Message) -ForegroundColor Red
    Write-Host $_.InvocationInfo.PositionMessage
    exit 1
} finally {
    if ($polarStage) {
        $resolvedStage = [IO.Path]::GetFullPath($polarStage)
        if ($resolvedStage.StartsWith($polarRoot + '\.u_',[StringComparison]::OrdinalIgnoreCase)) { Remove-Item -LiteralPath $resolvedStage -Recurse -Force -ErrorAction SilentlyContinue }
    }
    if ($polarTranscript) { Stop-Transcript | Out-Null }
}
