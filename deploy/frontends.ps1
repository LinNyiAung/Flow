# Build the web app (Flutter) and the admin panel (React) on this laptop and upload them to the VPS.
# See docs/hosting-zcom-move.md, step 8.
#
#   .\deploy\frontends.ps1 -Server toepwar            # both
#   .\deploy\frontends.ps1 -Server toepwar -Web       # web app only
#   .\deploy\frontends.ps1 -Server toepwar -Admin     # admin panel only
#
# -Server is the ssh name from ~/.ssh/config (it logs in as ubuntu, which owns /srv/toepwar/web and /admin).
# Each site is uploaded to a fresh folder and swapped in with one rename; the previous version stays as
# /srv/toepwar/<site>.old so a bad build can be swapped back by hand.
param(
    [Parameter(Mandatory)] [string] $Server,
    [switch] $Web,
    [switch] $Admin,
    # Temporary address until the domain is bought; then https://api.toepwar.com
    [string] $Api = 'https://api.118-27-149-56.sslip.io'
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
if (-not $Web -and -not $Admin) { $Web = $true; $Admin = $true }

function Invoke-Checked([scriptblock] $Cmd) {
    & $Cmd
    if ($LASTEXITCODE -ne 0) { throw "Failed: $Cmd" }
}

function Send-Site([string] $Dir, [string] $Name) {
    $base = "/srv/toepwar/$Name"
    Invoke-Checked { ssh $Server "rm -rf $base.new" }
    Invoke-Checked { scp -r -q $Dir "${Server}:$base.new" }
    Invoke-Checked { ssh $Server "chmod -R a+rX $base.new && rm -rf $base.old && mv $base $base.old && mv $base.new $base" }
    Write-Host "Uploaded $Name." -ForegroundColor Green
}

Write-Host "API address built into the sites: $Api"

if ($Admin) {
    Push-Location "$Repo\admin"
    try {
        $env:VITE_API_BASE_URL = $Api
        Invoke-Checked { npm ci }
        Invoke-Checked { npm run build }
    } finally {
        Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
        Pop-Location
    }
    Send-Site "$Repo\admin\dist" 'admin'
}

if ($Web) {
    Push-Location "$Repo\frontend"
    try { Invoke-Checked { flutter build web --release "--dart-define=API_BASE_URL=$Api" } }
    finally { Pop-Location }
    Send-Site "$Repo\frontend\build\web" 'web'
}
