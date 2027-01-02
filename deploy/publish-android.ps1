# Puts a finished Android app online, as https://toepwar.app/download/ToePwar-<version>.apk. See docs/android-release.md.
#
#   .\deploy\publish-android.ps1 <file.apk>
#
# It checks the file first, never replaces one that is already online, and at the end downloads it again to compare.
# The app is offered to people only once its address is on the admin App versions page.
param(
    [Parameter(Mandatory)] [string] $Apk,
    [string] $Server = 'toepwar',
    [string] $Site = 'https://toepwar.app'
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Apk = (Resolve-Path $Apk).Path

$check = & "$Repo\frontend\android\check-release.ps1" $Apk 6>&1 | ForEach-Object { "$_" }
$check | ForEach-Object { Write-Host $_ }
if ($check -notcontains 'Fit to hand out.') { Write-Host 'Nothing was put online.' -ForegroundColor Red; exit 1 }
$version = ($check | Select-String '^Version ([0-9.]+), build').Matches[0].Groups[1].Value
$name = "ToePwar-$version.apk"
$hash = (Get-FileHash $Apk -Algorithm SHA256).Hash.ToLower()

function Invoke-Checked([string] $What, [scriptblock] $Cmd) {
    & $Cmd
    if ($LASTEXITCODE -ne 0) { Write-Host "$What did not work. Nothing new is offered to people." -ForegroundColor Red; exit 1 }
}

Write-Host "`nSending $name (may take a few minutes) ..."
Invoke-Checked 'Sending the file' { scp $Apk "${Server}:$name.new" }
Invoke-Checked 'Sending the set-up script' { scp -q "$PSScriptRoot\server\add-download.sh" "${Server}:add-download.sh" }
# The same file again is fine; another one under the same version is not.
$remote = "set -e; tr -d '\r' < add-download.sh > add-download.run; sudo bash add-download.run; rm -f add-download.sh add-download.run; " +
    "echo '$hash  $name.new' | sha256sum -c --quiet; f=/srv/toepwar/download/$name; " +
    "if [ -e `$f ] && ! cmp -s `$f $name.new; then rm -f $name.new; echo 'Version $version is already online with another file. Raise the version in pubspec.yaml.' >&2; exit 1; fi; " +
    "sudo install -m 644 $name.new `$f; rm -f $name.new"
Invoke-Checked 'Putting the file in place' { ssh $Server $remote }

Write-Host 'Downloading it again to compare ...'
$url = "$Site/download/$name"
$copy = Join-Path ([IO.Path]::GetTempPath()) "$([guid]::NewGuid()).apk"
try {
    & curl.exe -sS -f -o $copy $url
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash $copy -Algorithm SHA256).Hash.ToLower() -ne $hash) {
        Write-Host "The file at $url is not the one that was sent." -ForegroundColor Red; exit 1
    }
} finally { Remove-Item $copy -ErrorAction SilentlyContinue }
Write-Host "`nALL DONE. The app is online at:" -ForegroundColor Green
Write-Host "  $url"
Write-Host 'Add that address on the admin App versions page to offer it to people.'
