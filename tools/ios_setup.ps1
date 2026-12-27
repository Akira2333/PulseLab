# Optional iOS monitor dependencies only. No system-wide package or driver installation.
[CmdletBinding()]
param(
    [string] $PythonPath = '',
    [switch] $CheckOnly
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$venv=Join-Path $root 'build\ios-venv'
$python=Join-Path $venv 'Scripts\python.exe'
$script=Join-Path $PSScriptRoot 'ios_worker.py'
$requiredVersion='11.84.0'
$oldTmp=$env:TMP
$oldTemp=$env:TEMP
$oldCache=$env:PIP_CACHE_DIR
try {
    $env:TEMP=$env:TMP=(New-Item -Force -ItemType Directory -Path (Join-Path $root 'build\ios-temp')).FullName
    $env:PIP_CACHE_DIR=(New-Item -Force -ItemType Directory -Path (Join-Path $root 'build\ios-pip-cache')).FullName
    if (-not $CheckOnly) {
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
            if (-not $PythonPath) {
                $launcher=Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
                if ($launcher) {
                    $PythonPath=& $launcher.Source -3.12 -I -B -c 'import sys;print(sys.executable)'
                }
            }
            if (-not $PythonPath -or -not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
                throw 'Install 64-bit Python 3.12, or supply -PythonPath with the full path to Python 3.12 x64.'
            }
            & $PythonPath -I -B -c "import sys;sys.exit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 else 1)"
            if ($LASTEXITCODE -ne 0) { throw 'Use a 64-bit Python 3.12 interpreter for this isolated bridge.' }
            & $PythonPath -I -B -m venv $venv
            if ($LASTEXITCODE -ne 0) { throw 'Creating local Python environment failed.' }
        }
        & $python -I -B -m pip install --disable-pip-version-check --no-compile --prefer-binary --index-url https://pypi.org/simple "pymobiledevice3==$requiredVersion"
        if ($LASTEXITCODE -ne 0) { throw 'iOS dependencies failed to install. Check access to PyPI.' }
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'iOS local runtime not installed.' }
    & $python -I -B -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'The iOS dependency set is incomplete.' }
    & $python -I -B -X utf8 -u $script check
    if ($LASTEXITCODE -ne 0) { throw 'The iOS module import check failed.' }
    Write-Host 'PASS. Offline dependency check only. No device discovery or pairing performed.'
}
finally {
    $env:TMP=$oldTmp
    $env:TEMP=$oldTemp
    $env:PIP_CACHE_DIR=$oldCache
}
