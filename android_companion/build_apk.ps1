# Build & sign AirDeck Android Companion APK menggunakan Android SDK build-tools (tanpa Gradle bloat)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$sdkRoot = "$env:LOCALAPPDATA\Android\Sdk"
$buildTools = "$sdkRoot\build-tools\34.0.0"
$androidJar = "$sdkRoot\platforms\android-34\android.jar"
$jdkDir = Get-ChildItem "C:\Program Files\Microsoft\jdk-17*" -Directory -ErrorAction SilentlyContinue | Select-Object -First 1
$javaHome = if ($jdkDir) { $jdkDir.FullName } elseif ($env:JAVA_HOME) { $env:JAVA_HOME } else { throw "JDK 17 tidak ditemukan (set JAVA_HOME atau pasang Microsoft JDK 17)." }

$aapt2 = "$buildTools\aapt2.exe"
$d8 = "$buildTools\d8.bat"
$zipalign = "$buildTools\zipalign.exe"
$apksigner = "$buildTools\apksigner.bat"
$javac = "$javaHome\bin\javac.exe"
$keytool = "$javaHome\bin\keytool.exe"

$buildDir = Join-Path $root "build"
$genDir = Join-Path $buildDir "gen"
$objDir = Join-Path $buildDir "obj"
$resFlatDir = Join-Path $buildDir "res_flat"
$dexDir = Join-Path $buildDir "dex"

if (Test-Path $buildDir) { Remove-Item -Recurse -Force $buildDir }
New-Item -ItemType Directory -Force -Path $genDir, $objDir, $resFlatDir, $dexDir | Out-Null

# 1. Compile semua resource XML & PNG
Write-Output "[1/6] Compiling resources..."
& $aapt2 compile --dir (Join-Path $root "res") -o (Join-Path $resFlatDir "res.zip")
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

# 2. Link resources & generate R.java + unaligned APK
Write-Output "[2/6] Linking APK & generating R.java..."
$unalignedApk = Join-Path $buildDir "airdeck_unaligned.apk"
& $aapt2 link `
    -o $unalignedApk `
    -I $androidJar `
    --manifest (Join-Path $root "AndroidManifest.xml") `
    --java $genDir `
    -R (Join-Path $resFlatDir "res.zip") `
    --auto-add-overlay
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

# 3. Compile seluruh sumber Java (termasuk R.java, MainActivity, AirDeckTileService)
Write-Output "[3/6] Compiling Java..."
$javaFiles = @((Join-Path $genDir "com\kloninghp\companion\R.java"))
$javaFiles += (Get-ChildItem -Path (Join-Path $root "src") -Recurse -Filter "*.java" | ForEach-Object { $_.FullName })
& $javac -encoding UTF-8 -source 11 -target 11 -classpath $androidJar -d $objDir @javaFiles
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

# 4. Convert .class -> classes.dex
Write-Output "[4/6] Dexing with d8..."
$classFiles = Get-ChildItem -Path $objDir -Recurse -Filter "*.class" | ForEach-Object { $_.FullName }
$env:JAVA_HOME = $javaHome
& $d8 --min-api 26 --release --lib $androidJar --output $dexDir @classFiles
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

# 5. Add classes.dex to APK & zipalign
Write-Output "[5/6] Packaging & zipalign..."
$jar = "$javaHome\bin\jar.exe"
& $jar uf $unalignedApk -C $dexDir classes.dex
if ($LASTEXITCODE -ne 0) { throw "jar uf failed" }

$alignedApk = Join-Path $buildDir "airdeck_aligned.apk"
& $zipalign -f 4 $unalignedApk $alignedApk
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

# 6. Sign APK with local debug keystore
Write-Output "[6/6] Signing APK..."
$keystore = Join-Path $root "kloning_debug.jks"
if (-not (Test-Path $keystore)) {
    & $keytool -genkeypair -v -keystore $keystore -storepass kloning123 -keypass kloning123 -alias kloning -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=AirDeck, OU=Dev, O=Local, L=ID, S=ID, C=ID"
    if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
}

$finalApk = Join-Path $root "AirDeck.apk"
& $apksigner sign --ks $keystore --ks-pass pass:kloning123 --key-pass pass:kloning123 --out $finalApk $alignedApk
if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed" }
& $apksigner verify $finalApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }
Write-Output "BUILD_SUCCESS: $finalApk"
