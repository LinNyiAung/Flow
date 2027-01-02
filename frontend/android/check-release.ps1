# Says whether an APK is fit to hand out: the app's own ID, the owner's key, the live server, no test settings.
#   powershell -ExecutionPolicy Bypass -File frontend\android\check-release.ps1 <file.apk>
param([Parameter(Mandatory)][string]$Apk)
$ErrorActionPreference = 'Stop'
$tools = Get-ChildItem "$env:LOCALAPPDATA\Android\Sdk\build-tools" -Directory | Sort-Object { [version]($_.Name -replace '-.*') } | Select-Object -Last 1
if (-not $env:JAVA_HOME) { $env:JAVA_HOME = "$env:ProgramFiles\Android\Android Studio\jbr" }
$badging = (& "$($tools.FullName)\aapt2.exe" dump badging $Apk) -join "`n"
$manifest = (& "$($tools.FullName)\aapt2.exe" dump xmltree $Apk --file AndroidManifest.xml) -join "`n"
$signers = (& "$($tools.FullName)\apksigner.bat" verify --print-certs --min-sdk-version 24 $Apk) -join "`n"
$bad = 0
function Check([string]$what, [bool]$ok) { if ($ok) { Write-Host "ok    $what" } else { Write-Host "WRONG $what" -ForegroundColor Red; $script:bad++ } }

Check 'the app ID is app.toepwar' ($badging -match "package: name='app\.toepwar' ")
Check 'made for API 36' ($badging -match "targetSdkVersion:'36'")
Check 'signed, and not with the debug key' (($signers -match 'certificate DN: CN=Toe Pwar') -and ($signers -notmatch 'Android Debug'))
Check 'cannot be debugged' ($badging -notmatch 'application-debuggable')
Check 'no exception for plain HTTP' ($manifest -notmatch 'networkSecurityConfig|usesCleartextTraffic')
Check 'no access to photos, videos or storage' ($badging -notmatch 'READ_MEDIA_|EXTERNAL_STORAGE')
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path $Apk))
try {
  $libs = @($zip.Entries | Where-Object { $_.Name -eq 'libapp.so' })
  foreach ($lib in $libs) {
    $stream = $lib.Open(); $memory = New-Object IO.MemoryStream; $stream.CopyTo($memory); $stream.Dispose()
    $text = [Text.Encoding]::GetEncoding(28591).GetString($memory.ToArray())
    Check "talks to the live server ($($lib.FullName))" ($text.Contains('https://api.toepwar.app') -and -not $text.Contains('http://10.0.2.2'))
  }
  Check 'holds the app' ($libs.Count -gt 0)
} finally { $zip.Dispose() }
if ($badging -match "versionCode='(\d+)' versionName='([^']+)'") { Write-Host "Version $($Matches[2]), build $($Matches[1])" }
if ("$signers" -match 'SHA-256 digest: (\w+)') { Write-Host "Key fingerprint $($Matches[1])" }
if ($bad) { Write-Host "NOT fit to hand out: $bad problem(s)." -ForegroundColor Red; exit 1 }
Write-Host 'Fit to hand out.' -ForegroundColor Green
