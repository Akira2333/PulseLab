[CmdletBinding()]
param([string]$Sdk = $env:ANDROID_SDK_ROOT, [string]$Jdk = $env:JAVA_HOME, [string]$BuildTools="34.0.0")
$ErrorActionPreference = 'Stop'
if (!$Sdk) { $Sdk=$env:ANDROID_HOME }
if (!$Sdk -or !$Jdk) { throw 'Set ANDROID_SDK_ROOT and JAVA_HOME (JDK 17).' }
function Invoke-PeerBuildStep([string]$program) {
    & $program @args
    if ($LASTEXITCODE) { throw "Build failed: $program" }
}
$shared = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..\android\src\io\pulselab\agent").Path
$output = Join-Path $PSScriptRoot 'build'
$work = Join-Path $output ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path "$work\classes","$work\dex" | Out-Null
$tools = "$Sdk\build-tools\$BuildTools"
$platform = "$Sdk\platforms\android-34\android.jar"
$sources = @(Get-ChildItem -LiteralPath "$PSScriptRoot\src" -File -Recurse -Filter *.java | Select-Object -ExpandProperty FullName)
$sources += "$shared\Wire.java", "$shared\Telemetry.java"
Invoke-PeerBuildStep "$tools\aapt2.exe" link -o "$work\raw.apk" --manifest "$PSScriptRoot\AndroidManifest.xml" -I $platform
Invoke-PeerBuildStep "$Jdk\bin\javac.exe" -encoding UTF-8 --release 8 -classpath $platform -d "$work\classes" @sources
Invoke-PeerBuildStep "$Jdk\bin\jar.exe" cf "$work\peer.jar" -C "$work\classes" .
Invoke-PeerBuildStep "$Jdk\bin\java.exe" -cp "$tools\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $platform --output "$work\dex" "$work\peer.jar"
Invoke-PeerBuildStep "$Jdk\bin\jar.exe" uf "$work\raw.apk" -C "$work\dex" .
$apk = Join-Path $output 'PulseLab-example-unsigned.apk'
Invoke-PeerBuildStep "$tools\zipalign.exe" -f 4 "$work\raw.apk" "$apk"
Invoke-PeerBuildStep "$tools\zipalign.exe" -c 4 "$apk"
$hash = [System.Security.Cryptography.SHA256]::Create()
try {
    $sum = [BitConverter]::ToString($hash.ComputeHash([IO.File]::ReadAllBytes($apk))).Replace('-', '')
    Write-Output "$sum  $apk"
} finally {
    $hash.Dispose()
}
