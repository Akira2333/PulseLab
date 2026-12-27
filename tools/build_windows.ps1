[CmdletBinding()]
param([string] $PythonPath)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $python = Join-Path $root ".venv\Scripts\python.exe"
    if ($PythonPath) { $python = (Resolve-Path -LiteralPath $PythonPath).Path }
    if (-not (Test-Path $python)) { throw "Create .venv and install requirements-build.txt first." }
    $out = Join-Path $root "build"
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $icon = Join-Path $out 'pulse.ico'
    Add-Type -AssemblyName System.Drawing
    $bmp = [System.Drawing.Bitmap]::new(128,128)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.Clear([System.Drawing.Color]::FromArgb(89,229,186))
    $pen = [System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(9,27,24),10)
    $pen.LineJoin=[System.Drawing.Drawing2D.LineJoin]::Round
    $g.DrawLines($pen,[System.Drawing.Point[]]@('15,67','39,67','52,29','72,100','88,49','96,67','113,67'))
    $ico = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
    $file = [System.IO.File]::Create($icon)
    try { $ico.Save($file) } finally { $file.Dispose(); $ico.Dispose(); $pen.Dispose(); $g.Dispose(); $bmp.Dispose() }
    $ver = (Get-Content -Raw -LiteralPath 'VERSION').Trim()
    if ($ver -notmatch '^\d+\.\d+\.\d+$') { throw "Invalid VERSION" }
    $nums = $ver.Replace('.', ',') + ',0'
    $versionFile = Join-Path $out 'version_info.txt'
    @"
VSVersionInfo(ffi=FixedFileInfo(filevers=($nums),prodvers=($nums),mask=63,flags=0,OS=262148,fileType=1,subtype=0,date=(0,0)),
kids=[StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription','PulseLab for Windows'),StringStruct('FileVersion','$ver'),StringStruct('ProductName','PulseLab'),StringStruct('ProductVersion','$ver'),StringStruct('OriginalFilename','PulseLab.exe')])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])
"@ | Set-Content -Encoding ASCII -LiteralPath $versionFile
    & $python -m PyInstaller --noconfirm --log-level WARN --windowed --onefile --name PulseLab --icon $icon --version-file $versionFile --specpath $out --add-data "$root\web;web" --add-data "$root\tools\mk550_host.cs;tools" --add-data "$root\VERSION;." "$root\desktop.py"
    if ($LASTEXITCODE -ne 0) { throw "EXE build failed." }
    & $python -m PyInstaller --noconfirm --log-level WARN --console --onefile --name PulseLab-CLI --icon $icon --version-file $versionFile --specpath $out --add-data "$root\web;web" --add-data "$root\tools\mk550_host.cs;tools" --add-data "$root\VERSION;." "$root\cli.py"
    if ($LASTEXITCODE -ne 0) { throw "CLI build failed." }
    Write-Host ("Built desktop and CLI in " + (Join-Path $root 'dist'))
} finally {
    Pop-Location
}
