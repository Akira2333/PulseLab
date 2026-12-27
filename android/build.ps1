[CmdletBinding()]
param(
    [string] $Sdk = $env:ANDROID_SDK_ROOT,
    [string] $Jdk = $env:JAVA_HOME,
    [string] $D8Jar = $env:PULSELAB_D8_JAR,
    [string] $BuildTools = "34.0.0",
    [string] $Keystore = $env:PULSELAB_KEYSTORE,
    [string] $AliasName = "pulselab",
    [string] $BridgePython,
    [switch] $CompileOnly,
    [switch] $TestsOnly
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if (-not $Sdk) { $Sdk = $env:ANDROID_HOME }
if (-not $Jdk) { throw "Specify -Jdk or JAVA_HOME (JDK 17)." }
function Invoke-CheckedTool {
    param([string] $Program)
    & $Program @args
    if ($LASTEXITCODE -ne 0) { throw "Tool failed ($LASTEXITCODE) $Program" }
}
$java = Join-Path $Jdk 'bin\java.exe'
$javac = Join-Path $Jdk 'bin\javac.exe'
$jar = Join-Path $Jdk 'bin\jar.exe'
$work = Join-Path $PSScriptRoot ("build\" + [guid]::NewGuid().ToString("N"))
$classes = Join-Path $work "classes"
$testClasses = Join-Path $work "tests"
$dex = Join-Path $work "dex"
New-Item -ItemType Directory -Path $classes,$testClasses,$dex -Force | Out-Null
$source = Join-Path $PSScriptRoot 'src\io\pulselab\agent'
$testFiles = Get-ChildItem "$PSScriptRoot\tests\io\pulselab\agent\*.java" -File | Select-Object -ExpandProperty FullName
$oldPassword = $env:PULSELAB_STOREPASS
try {
    Invoke-CheckedTool $javac --release 8 -encoding UTF-8 -d $testClasses "$source\Wire.java" "$source\Frames.java" "$source\Telemetry.java" "$source\OverlayPolicy.java" @testFiles
    Invoke-CheckedTool $java -ea -classpath $testClasses io.pulselab.agent.AgentTest
    if ($BridgePython) { Invoke-CheckedTool $BridgePython "$PSScriptRoot\tests\bridge_smoke.py" $java $testClasses }
    if ($TestsOnly) {
        Invoke-CheckedTool $javac --release 8 -encoding UTF-8 -d $testClasses "$source\LocalSignals.java" "$source\LocalTwin.java" "$PSScriptRoot\tests\localcollector\LocalSignalsTest.java"
        Invoke-CheckedTool $java -ea -classpath $testClasses io.pulselab.agent.LocalSignalsTest
        return
    }
    if (-not $Sdk) { throw "Specify -Sdk or ANDROID_SDK_ROOT (SDK 34)." }
    $tools = Join-Path $Sdk "build-tools\$BuildTools"
    $platform = Join-Path $Sdk "platforms\android-34\android.jar"
    $aapt = Join-Path $tools "aapt2.exe"
    Invoke-CheckedTool $aapt compile --dir "$PSScriptRoot\res" -o "$work\res.zip"
    Invoke-CheckedTool $aapt link -o "$work\raw.apk" --manifest "$PSScriptRoot\AndroidManifest.xml" -I $platform --java "$work\generated" "$work\res.zip"
    $javaFiles = @(Get-ChildItem -File "$source\*.java" | Select-Object -ExpandProperty FullName)
    $javaFiles += "$work\generated\io\pulselab\agent\R.java"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $native = Join-Path $work "payload"
    $jars = @()
    foreach ($line in Get-Content "$PSScriptRoot\deps\checksums.txt") {
        if ($line -notmatch '^([0-9a-f]{64})  ([a-z0-9-]+\.(aar|jar))$') { throw "Invalid dependency record" }
        $expected, $file, $extension = $Matches[1], $Matches[2], $Matches[3]
        $artifact = Join-Path "$PSScriptRoot\deps" $file
        if ((Get-FileHash $artifact -Algorithm SHA256).Hash -ne $expected) { throw "Dependency changed: $file" }
        if ($extension -eq 'jar') { $jars += $artifact; continue }
        $aar = [IO.Compression.ZipFile]::OpenRead($artifact)
        try {
            $lib = Join-Path $work "$file.jar"
            [IO.Compression.ZipFileExtensions]::ExtractToFile($aar.GetEntry('classes.jar'), $lib)
            $jars += $lib
            foreach ($item in $aar.Entries) {
                if ($item.FullName -match '^jni/(arm64-v8a|armeabi-v7a|x86|x86_64)/(lib[a-z0-9_]+\.so)$') {
                    $directory = Join-Path $native ("lib\" + $Matches[1])
                    $target = Join-Path $directory $Matches[2]
                    New-Item -ItemType Directory -Path $directory -Force | Out-Null
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($item, $target)
                }
            }
        } finally { $aar.Dispose() }
    }
    Invoke-CheckedTool $javac --release 8 -encoding UTF-8 -classpath ($platform + ";" + ($jars -join ";")) -d $classes @javaFiles
    Invoke-CheckedTool $javac --release 8 -encoding UTF-8 -classpath "$classes;$platform" -d $testClasses "$PSScriptRoot\tests\localcollector\LocalSignalsTest.java" "$PSScriptRoot\tests\localcollector\PageFramesTest.java"
    Invoke-CheckedTool $java -ea -classpath "$testClasses;$classes" io.pulselab.agent.LocalSignalsTest
    Invoke-CheckedTool $java -ea -classpath "$testClasses;$classes" io.pulselab.agent.PageFramesTest
    if ($CompileOnly) { return }
    Invoke-CheckedTool $jar cf "$work\input.jar" -C $classes .
    if (!$D8Jar) {
        $studio = $env:STUDIO_HOME
        if (!$studio) { $studio = Join-Path (Split-Path -Parent (Resolve-Path -LiteralPath $Sdk).Path) 'android-studio' }
        $bundled = Join-Path $studio 'plugins\android\lib\r8.jar'
        if (Test-Path -LiteralPath $bundled -PathType Leaf) { $D8Jar = $bundled } else { $D8Jar = "$tools\lib\d8.jar" }
    }
    if (!(Test-Path -LiteralPath $D8Jar -PathType Leaf)) { throw 'Set PULSELAB_D8_JAR or pass -D8Jar with a valid R8/D8 JAR.' }
    Invoke-CheckedTool $java -Xmx3g -cp $D8Jar com.android.tools.r8.D8 --release --min-api 26 --lib $platform --output $dex "$work\input.jar" @jars
    Invoke-CheckedTool $jar uf "$work\raw.apk" -C $dex . -C $native lib
    Invoke-CheckedTool "$tools\zipalign.exe" -f 4 "$work\raw.apk" "$work\aligned.apk"
    if (-not $Keystore) {
        $keyRoot = Join-Path $env:LOCALAPPDATA 'PulseLab\signing'
        New-Item -ItemType Directory -Force -Path $keyRoot | Out-Null
        $Keystore = Join-Path $keyRoot 'development.p12'
        $passFile = Join-Path $keyRoot 'development.dpapi'
        if (-not (Test-Path -LiteralPath $Keystore)) {
            $env:PULSELAB_STOREPASS = [guid]::NewGuid().ToString("N")
            ConvertTo-SecureString $env:PULSELAB_STOREPASS -AsPlainText -Force |
                ConvertFrom-SecureString | Set-Content -Encoding ASCII -LiteralPath $passFile
            Invoke-CheckedTool "$Jdk\bin\keytool.exe" -genkeypair -alias $AliasName -keystore $Keystore -storetype PKCS12 '-storepass:env' PULSELAB_STOREPASS -keyalg RSA -keysize 3072 -validity 9125 -dname 'CN=PulseLab Local Development'
        } else {
            $secret = Get-Content -LiteralPath $passFile | ConvertTo-SecureString
            $env:PULSELAB_STOREPASS = [Net.NetworkCredential]::new("", $secret).Password
        }
    }
    if (-not $env:PULSELAB_STOREPASS) { throw "Set PULSELAB_STOREPASS to sign with the specified keystore." }
    $signer = Join-Path $tools "lib\apksigner.jar"
    Invoke-CheckedTool $java -jar $signer sign --ks $Keystore --ks-key-alias $AliasName --ks-pass env:PULSELAB_STOREPASS --out "$work\PulseLab.apk" "$work\aligned.apk"
    Invoke-CheckedTool $java -jar $signer verify --verbose "$work\PulseLab.apk"
    Invoke-CheckedTool "$tools\zipalign.exe" -c 4 "$work\PulseLab.apk"
    $dist = Join-Path (Split-Path $PSScriptRoot -Parent) 'dist'
    New-Item -ItemType Directory -Path $dist -Force | Out-Null
    Copy-Item -LiteralPath "$work\PulseLab.apk" -Destination (Join-Path $dist 'PulseLab.apk') -Force
    Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $dist 'PulseLab.apk')
} finally {
    $env:PULSELAB_STOREPASS = $oldPassword
    $resolved = (Resolve-Path -LiteralPath $work).Path
    $prefix = (Join-Path $PSScriptRoot 'build') + '\'
    if ($resolved.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and (Split-Path $resolved -Leaf) -match '^[0-9a-f]{32}$') {
        Remove-Item -Recurse -Force -LiteralPath $resolved
    }
}
