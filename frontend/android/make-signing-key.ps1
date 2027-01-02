# Makes the key that signs the public Android app. Run once, by the owner, in a terminal:
#   powershell -ExecutionPolicy Bypass -File frontend\android\make-signing-key.ps1
# It asks for a new password and writes two files to C:\Users\<you>\toepwar-signing, outside the repository:
#   upload.jks       the key
#   key.properties   the password, which the build reads
# Keep a copy of both somewhere safe. Without them no update of the app can be made: everyone would have to
# uninstall it and install a new one.
param([string]$Folder = (Join-Path $env:USERPROFILE 'toepwar-signing'))
$ErrorActionPreference = 'Stop'

$jks = Join-Path $Folder 'upload.jks'
$props = Join-Path $Folder 'key.properties'
if ((Test-Path $jks) -or (Test-Path $props)) {
  Write-Host "There is already a key in $Folder. Nothing was changed." -ForegroundColor Yellow
  exit 1
}

$keytool = @(
  "$env:ProgramFiles\Android\Android Studio\jbr\bin\keytool.exe",
  $(if ($env:JAVA_HOME) { "$env:JAVA_HOME\bin\keytool.exe" })
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $keytool) { Write-Host 'keytool was not found. Is Android Studio installed?' -ForegroundColor Red; exit 1 }

function Read-Password([string]$prompt) {
  $secure = Read-Host $prompt -AsSecureString
  $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
  try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

Write-Host 'Choose a password for the key: at least 12 letters and numbers. Nothing shows while you type.'
while ($true) {
  $password = Read-Password 'New password'
  if ($password -notmatch '^[A-Za-z0-9]{12,}$') { Write-Host 'Please use at least 12 letters and numbers, nothing else.' -ForegroundColor Yellow; continue }
  if ($password -cne (Read-Password 'The same again')) { Write-Host 'The two are not the same. Please try again.' -ForegroundColor Yellow; continue }
  break
}

New-Item -ItemType Directory -Force $Folder | Out-Null
# Through the environment, so that the password is not in the command line that other programs can see.
$env:TOEPWAR_KEY_PASSWORD = $password
try {
  $ErrorActionPreference = 'Continue' # keytool writes its progress as if it were an error
  & $keytool -genkeypair -keystore $jks -storetype PKCS12 -alias upload -keyalg RSA -keysize 4096 -validity 18250 `
    -dname 'CN=Toe Pwar' -storepass:env TOEPWAR_KEY_PASSWORD -keypass:env TOEPWAR_KEY_PASSWORD 2>$null
  $code = $LASTEXITCODE
  $ErrorActionPreference = 'Stop'
  if ($code -ne 0 -or -not (Test-Path $jks)) { Write-Host 'The key could not be made.' -ForegroundColor Red; exit 1 }
  [IO.File]::WriteAllText($props, "storeFile=upload.jks`nkeyAlias=upload`nstorePassword=$password`n")
  # Only this Windows user can open the folder.
  & icacls $Folder /inheritance:r /grant:r "$([Security.Principal.WindowsIdentity]::GetCurrent().Name):(OI)(CI)F" | Out-Null
  $print = & $keytool -list -v -keystore $jks -alias upload -storepass:env TOEPWAR_KEY_PASSWORD 2>$null |
    Where-Object { $_ -match 'SHA256:' } | Select-Object -First 1
} finally {
  Remove-Item Env:TOEPWAR_KEY_PASSWORD -ErrorAction SilentlyContinue
  $password = $null
}

Write-Host ''
Write-Host 'ALL DONE. The key is made.' -ForegroundColor Green
Write-Host "Folder: $Folder"
Write-Host "Fingerprint (not secret): $("$print".Trim())"
Write-Host 'Now copy that folder to a safe place, such as a USB stick, and keep the password in your password manager.'
