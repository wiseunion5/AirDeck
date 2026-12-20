# Build & sign AirDeck Android Companion APK menggunakan Android SDK build-tools (tanpa Gradle bloat)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$sdkRoot = if ($env:ANDROID_HOME -and (Test-Path $env:ANDROID_HOME)) {
    $env:ANDROID_HOME
} elseif ($env:ANDROID_SDK_ROOT -and (Test-Path $env:ANDROID_SDK_ROOT)) {
    $env:ANDROID_SDK_ROOT
} else {
    "$env:LOCALAPPDATA\Android\Sdk"
}

$btDirObj = Get-ChildItem (Join-Path $sdkRoot "build-tools") -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^(34|35)\.' } |
    Sort-Object Name -Descending |
    Select-Object -First 1
if (-not $btDirObj) {
    throw "Android SDK build-tools 34.x/35.x tidak ditemukan di $sdkRoot\build-tools."
}
$buildTools = $btDirObj.FullName

$androidJar = Join-Path $sdkRoot "platforms\android-34\android.jar"
if (-not (Test-Path $androidJar)) {
    $platObj = Get-ChildItem (Join-Path $sdkRoot "platforms") -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^android-(3[4-9]|[4-9]\d)$' } |
        Sort-Object Name -Descending |
        Select-Object -First 1
    if ($platObj) {
        $androidJar = Join-Path $platObj.FullName "android.jar"
    }
}
if (-not (Test-Path $androidJar)) {
    throw "android.jar (API 34+) tidak ditemukan di $sdkRoot\platforms."
}

$javaHome = $null
if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME "bin\javac.exe"))) {
    $javaHome = $env:JAVA_HOME
} else {
    $jdkCandidates = @(
        "C:\Program Files\Microsoft\jdk-17*",
        "C:\Program Files\Eclipse Adoptium\jdk-17*",
        "C:\Program Files\Java\jdk-17*"
    )
    foreach ($pat in $jdkCandidates) {
        $jdkDir = Get-ChildItem $pat -Directory -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($jdkDir) {
            $javaHome = $jdkDir.FullName
            break
        }
    }
}
if (-not $javaHome) {
    throw "JDK 17 tidak ditemukan (set JAVA_HOME atau pasang OpenJDK 17)."
}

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

# 6. Sign APK (mendukung override keystore lewat env AIRDECK_KEYSTORE & AIRDECK_KS_PASS)
Write-Output "[6/6] Signing APK..."
$keystore = if ($env:AIRDECK_KEYSTORE) { $env:AIRDECK_KEYSTORE } else { Join-Path $root "kloning_debug.jks" }
$ksPass = if ($env:AIRDECK_KS_PASS) { $env:AIRDECK_KS_PASS } else { "kloning123" }
if (-not (Test-Path $keystore)) {
    & $keytool -genkeypair -v -keystore $keystore -storepass $ksPass -keypass $ksPass -alias kloning -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=AirDeck, OU=Dev, O=Local, L=ID, S=ID, C=ID"
    if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
}

$finalApk = Join-Path $root "AirDeck.apk"
$env:AIRDECK_SIGN_PASS = $ksPass
try {
    & $apksigner sign --ks $keystore --ks-pass env:AIRDECK_SIGN_PASS --key-pass env:AIRDECK_SIGN_PASS --out $finalApk $alignedApk
    if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed" }
} finally {
    Remove-Item Env:\AIRDECK_SIGN_PASS -ErrorAction SilentlyContinue
}
& $apksigner verify $finalApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }
Write-Output "BUILD_SUCCESS: $finalApk"
