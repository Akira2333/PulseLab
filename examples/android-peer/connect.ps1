[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-zA-Z0-9_\[][a-zA-Z0-9_.:\[\]%-]{0,254}$')][string]$Serial,
    [ValidatePattern('^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$')][string]$Package='io.pulselab.example',
    [string]$Exe, [switch]$Open
)
$ErrorActionPreference = 'Stop'
if ($Package.Length -gt 255) { throw 'Invalid Android applicationId' }
$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
if (!$Exe) {
    $Exe = Join-Path $root 'dist\PulseLab.exe'
    if (!(Test-Path -LiteralPath $Exe -PathType Leaf)) { $Exe = Join-Path $root 'PulseLab.exe' }
    $versionPath = Join-Path $root 'VERSION'
    if (!(Test-Path -LiteralPath $Exe -PathType Leaf) -and (Test-Path -LiteralPath $versionPath -PathType Leaf)) {
        $version = (Get-Content -LiteralPath $versionPath -Raw).Trim()
        if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid VERSION.' }
        $Exe = Join-Path $root "dist\$version\PulseLab.exe"
    }
}
if (!(Test-Path -LiteralPath $Exe -PathType Leaf)) { throw 'Build dist\PulseLab.exe or supply -Exe with the desktop program path.' }
$Exe = (Resolve-Path -LiteralPath $Exe).Path
$out = Join-Path $root 'build\peer-reports'
New-Item -ItemType Directory -Force -Path $out | Out-Null
$file = Join-Path $out ('check-'+[guid]::NewGuid().ToString('N')+'.json')
$params = @('--android-agent',$Package,'--android-serial',$Serial)
$check = Start-Process -FilePath $Exe -ArgumentList ($params+@('--check-agent',('"'+$file+'"'))) -WindowStyle Hidden -Wait -PassThru
if (!(Test-Path -LiteralPath $file)) { throw 'Check failed before a report was written. Verify the EXE version and command line.' }
$report = Get-Content -LiteralPath $file -Encoding UTF8 -Raw | ConvertFrom-Json
Write-Output $file
Write-Output $report
if ($check.ExitCode -ne 0 -or !$report.ok) { throw 'Handshake failed. See the report above.' }
if ($Open) {
    # Explicitly requested visible desktop UI.
    Start-Process -FilePath $Exe -ArgumentList $params -WindowStyle Normal
}
