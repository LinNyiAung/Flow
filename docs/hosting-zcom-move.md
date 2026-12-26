# Moving Toe Pwar from Render to a Z.com VPS

**Why:** Render costs more than a small VPS. The Z.com Cloud VPS C1 plan costs 19,600 MMK a month: 1 vCPU, 2 GB RAM, 25 GB disk, Thailand data centre.

**State of the app:** still in development, no real users. So this is a simple rebuild on a new server, not a careful migration. The Render services keep running until the new server is checked. Until step 10 you can go back by pointing the domains at Render again.

## What moves where

Everything moves to one VPS. Caddy is the web front door: it serves the three sites and passes API calls to the backend, and it gets the HTTPS certificates by itself.

| Part | Today (Render) | After the move (VPS) |
|---|---|---|
| Backend (FastAPI) | Web service, `toepwar-t9vc.onrender.com` | `api.toepwar.com`. uvicorn runs behind Caddy as a systemd service. |
| Database | Render PostgreSQL | PostgreSQL 18 on the same VPS |
| Background jobs (reminders, insights, plan expiry) | Inside the backend process | Same; nothing to set up separately |
| Landing page | Static site | `toepwar.com`, with `www.toepwar.com` redirecting to it |
| Web app (Flutter) | Static site, `toepwarapp.onrender.com` | `app.toepwar.com` |
| Admin panel (React) | Static site | `admin.toepwar.com` |
| Android app | Built with the onrender address | A new build with the new address |

## Decisions already made

- **Use your own domain** for everything, not the server's IP. The API address is built into the Android app, so the domain is what lets a future server move happen without a new app build. The plan uses `toepwar.com`; swap in your own if it is different.
- **Build the frontends on your laptop and upload them.** The web app and admin panel are built there, and one script builds and uploads both (step 8). The server doesn't build them because:
  - a Flutter web build needs several GB of disk and more memory than a 2 GB box can spare next to the backend;
  - Vite 7 needs a newer Node than Ubuntu ships.

  What this costs: pushing to GitHub no longer rebuilds the sites by itself, as Render did. You run one command instead. A GitHub Action can bring the automatic builds back later.
- **The landing page has no build step.** It deploys with the backend by the same server script, straight from the code.
- **One backend process (`--workers 1`).** The background jobs run inside the backend, so two processes would run every job twice.
- **Ubuntu 24.04 LTS.** Its Python 3.12 is the same version the tests run on.
- **PostgreSQL 18,** the same version as the test database.
- **Copy the Render database across once.** It isn't essential, but it keeps your admin account and the settings entered in the panel: plan prices, contact details, texts, app versions and AI provider choices.
- **No backups yet** (your call, because there are no users). They are the first item in "Before real users arrive".

## Who does what

**You:**
- the Z.com order and payment;
- DNS at your domain registrar;
- logging in to the server;
- copying the secret settings out of the Render dashboard;
- running the upload script.

**Me (on your word):** the code change in step 7, which switches every address to the new domain and adds the upload script to the repo.

Secrets (API keys, the database password, the email password, the Firebase key) only go onto the server by your hand. They never go into the repo or into chat.

---

## Step 0. Before you start

1. **Push main.** The server installs from GitHub `main`, and local main is 44 commits ahead.
2. **Decide the domain** and make sure you can edit its DNS records.
3. **Write down the current Render settings.** Open the backend service on Render, then **Environment**, and keep the tab open; you'll copy the values in step 4. Also open the Render database page and find its **External Database URL**, which you'll need in step 5.

## Step 1. Create the server

1. In the Z.com control panel, order **Cloud VPS C1** with the **Ubuntu 24.04** image.
2. Choose **SSH key** login if offered, and add your laptop's public key. If you don't have one, run `ssh-keygen -t ed25519` in PowerShell; the key is in `~/.ssh/id_ed25519.pub`. The upload script needs this key login too.
3. In the server's network or security settings (Z.com calls them security groups), allow incoming **TCP 22, 80 and 443** only.
4. Note the server's public IP address.

## Step 2. DNS

At your registrar, point all five names at the server's IP with **A records**:

| Name | Type | Value |
|---|---|---|
| `@` (toepwar.com itself) | A | server IP |
| `www` | A | server IP |
| `app` | A | server IP |
| `admin` | A | server IP |
| `api` | A | server IP |

If `toepwar.com` or `www` currently point at Render, change them, and remove any CNAME records for those names that point at Render. The landing page shows an error until step 8. That's fine with no users, and the onrender addresses keep working in the meantime.

Check from PowerShell; each should print the server's IP:

```powershell
'toepwar.com','www.toepwar.com','app.toepwar.com','admin.toepwar.com','api.toepwar.com' | ForEach-Object { Resolve-DnsName $_ -Type A | Select-Object Name, IPAddress }
```

## Step 3. Basic server setup

Log in with `ssh toepwar`. That is the name in `~/.ssh/config` on your laptop, and it logs in as the user `ubuntu`, because the server refuses root logins. Then run `sudo -i` to become root. Every server command in this guide runs as root, inside that `sudo -i`.

```bash
# Updates, plus automatic security updates (the export stops apt from stopping to ask questions)
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
apt update && apt -y full-upgrade
apt -y install unattended-upgrades git curl rsync python3.12-venv build-essential
dpkg-reconfigure -f noninteractive unattended-upgrades

# Firewall: SSH and web only (PostgreSQL stays private to the machine)
ufw allow OpenSSH && ufw allow 80,443/tcp && ufw --force enable

# 2 GB swap, so a memory spike slows the box down instead of killing the backend
# (Z.com's Ubuntu image already comes with a 4 GB swap file, /var/spool/swap/swapfile, so this only
#  adds one when `swapon --show` prints nothing.)
if [ -z "$(swapon --show --noheadings)" ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
echo 'vm.swappiness=10' > /etc/sysctl.d/99-swap.conf && sysctl --system

# A user the backend runs as (not root), and the folder the three sites are served from
useradd --system --create-home --home-dir /opt/toepwar --shell /usr/sbin/nologin toepwar
mkdir -p /srv/toepwar/landing /srv/toepwar/web /srv/toepwar/admin
# The upload script logs in as ubuntu, so ubuntu owns the folders it swaps
chown ubuntu:ubuntu /srv/toepwar /srv/toepwar/web /srv/toepwar/admin
```

Then turn off password logins. Ubuntu's cloud images put an override in `/etc/ssh/sshd_config.d/`, which beats `sshd_config` itself, so the setting goes in a file there that is read first:

```bash
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' > /etc/ssh/sshd_config.d/00-keys-only.conf
sshd -t && systemctl restart ssh
sshd -T | grep -iE '^(passwordauthentication|kbdinteractiveauthentication)'   # both should say "no"
```

**Test a new key login in a second window before closing the first.** If an update asked for a reboot (`ls /var/run/reboot-required` finds the file), run `reboot` once this is done.

**PostgreSQL 18** comes from the official PostgreSQL apt repository:

```bash
apt -y install postgresql-common
/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
apt -y install postgresql-18
```

Size it for a 2 GB box:

```bash
cat > /etc/postgresql/18/main/conf.d/toepwar.conf <<'EOF'
shared_buffers = 256MB
effective_cache_size = 768MB
work_mem = 4MB
maintenance_work_mem = 64MB
max_connections = 50
EOF
systemctl restart postgresql
```

Create the database. The password is random hex, so it never needs escaping in a URL. It prints once; keep it for step 4.

```bash
DBPASS=$(openssl rand -hex 24); echo "DB password: $DBPASS"
sudo -u postgres psql -c "CREATE ROLE toepwar LOGIN PASSWORD '$DBPASS';"
sudo -u postgres createdb -O toepwar toepwar
```

**Caddy:**

```bash
apt -y install debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
apt update && apt -y install caddy
```

## Step 4. The backend code and its settings

**Get the code.** If the GitHub repo is private, give the server a read-only deploy key:

```bash
sudo -u toepwar ssh-keygen -t ed25519 -N '' -f /opt/toepwar/.ssh/id_ed25519
cat /opt/toepwar/.ssh/id_ed25519.pub
```

Add the printed key on GitHub: the repo, then **Settings → Deploy keys → Add deploy key**. Leave "Allow write access" **off**. Then run:

```bash
sudo -u toepwar git clone git@github.com:LinNyiAung/Flow.git /opt/toepwar/app
sudo -u toepwar python3.12 -m venv /opt/toepwar/venv
sudo -u toepwar /opt/toepwar/venv/bin/pip install -r /opt/toepwar/app/backend/requirements.txt
```

**Settings file.** Create `/etc/toepwar/backend.env` with `mkdir -p /etc/toepwar && nano /etc/toepwar/backend.env`. Copy each variable from the Render Environment tab, one `NAME=value` per line, with no quotes and no `export`. Then make these changes:

| Variable | Value on the VPS |
|---|---|
| `DATABASE_URL` | `postgresql://toepwar:<DB password>@127.0.0.1:5432/toepwar` |
| `PUBLIC_BASE_URL` | `https://api.toepwar.com` (used in email verification links) |
| `CORS_ALLOWED_ORIGINS` | `https://toepwar.com,https://www.toepwar.com,https://app.toepwar.com,https://admin.toepwar.com` |
| `TRUST_FORWARDED_FOR` | **Delete this line.** It was for Render's proxy. See the note below. |
| `TRUSTED_PROXY_IPS` | Leave unset. |
| `FIREBASE_CREDENTIALS_JSON_STR` | Leave it out. Put the Firebase key in a file instead, as shown below the table. |
| `SECRET_KEY` | Copy it as is, so existing sign-ins stay valid. |
| everything else | Copy as is: `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`, the `*_MODEL` settings, `EMAIL_SENDER`, `EMAIL_PASSWORD`, `ADMIN_BOOTSTRAP_*`, any `AI_*` settings, and `SCHEDULER_TIMEZONE` and `DB_POOL_SIZE` if set. |

The Firebase key is a multi-line JSON value, which a settings file can't hold safely, so it goes in its own file. Paste the JSON from Render into `/etc/toepwar/firebase.json`, then add this line to `backend.env`:

```
FIREBASE_CREDENTIALS_PATH=/etc/toepwar/firebase.json
```

Lock both files down:

```bash
chown root:toepwar /etc/toepwar/firebase.json && chmod 640 /etc/toepwar/firebase.json
chmod 600 /etc/toepwar/backend.env
```

Don't put a `.env` file in `/opt/toepwar/app/backend`; the backend would read it too.

**Why `TRUST_FORWARDED_FOR` goes.** Caddy runs on the same machine, and the backend only listens on 127.0.0.1. The server software (uvicorn) already replaces the proxy's address with the visitor's real IP for requests from 127.0.0.1. Caddy ignores any made-up `X-Forwarded-For` a visitor sends, so the admin sign-in lockout still sees real addresses. Step 9 checks this.

## Step 5. Copy the Render database (optional)

Run these on the server. The Render URL is the External Database URL from step 0. Paste it when asked; that keeps it out of your shell history.

```bash
read -rs -p "Render external DB URL: " RENDER_URL; echo
pg_dump --format=custom --no-owner --no-acl "$RENDER_URL" -f /root/render.dump
pg_restore --no-owner --no-acl -d "postgresql://toepwar:$DBPASS@127.0.0.1:5432/toepwar" /root/render.dump
```

Note that `$DBPASS` only exists in the session where you created it; if you've logged out since, type the password from step 3 in its place.

A few "already exists" warnings from `pg_restore` about extensions or the `public` schema are normal. The deploy in step 6 brings the copy up to the newest database version.

If you skip this step, the backend starts with an empty database and creates the super admin from `ADMIN_BOOTSTRAP_EMAIL`, `ADMIN_BOOTSTRAP_PASSWORD` and `ADMIN_BOOTSTRAP_NAME`.

## Step 6. Run the backend and the landing page

**Service file** `/etc/systemd/system/toepwar.service`:

```ini
[Unit]
Description=Toe Pwar API
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
User=toepwar
Group=toepwar
WorkingDirectory=/opt/toepwar/app/backend
EnvironmentFile=/etc/toepwar/backend.env
ExecStart=/opt/toepwar/venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

**Caddy** in `/etc/caddy/Caddyfile`. Replace the whole file:

```
(security_headers) {
	header {
		X-Content-Type-Options nosniff
		X-Frame-Options DENY
		Referrer-Policy strict-origin-when-cross-origin
		Strict-Transport-Security "max-age=31536000"
	}
}

api.toepwar.com {
	reverse_proxy 127.0.0.1:8000 {
		flush_interval -1
	}
}

toepwar.com {
	import security_headers
	root * /srv/toepwar/landing
	encode zstd gzip
	header Cache-Control "no-cache"
	file_server
}

www.toepwar.com {
	redir https://toepwar.com{uri} permanent
}

app.toepwar.com {
	import security_headers
	root * /srv/toepwar/web
	encode zstd gzip
	header Cache-Control "no-cache"
	try_files {path} /index.html
	file_server
}

admin.toepwar.com {
	import security_headers
	root * /srv/toepwar/admin
	encode zstd gzip
	header Cache-Control "no-cache"
	try_files {path} /index.html
	file_server
}
```

What the less obvious lines do:
- `flush_interval -1` sends the AI chat reply to the app as it's written, instead of holding it until the end.
- `(security_headers)` is a snippet: nothing by itself, only what `import security_headers` puts into a site. It stops browsers guessing file types and showing our pages inside another site's frame, keeps full addresses from other sites, and makes browsers use HTTPS only. The `api` site doesn't import it: the backend sends the same headers itself, and they would arrive twice.
- `try_files … /index.html` makes a reload on any page of the web app open the app. It replaces the Rewrite rule the web app had on Render.
- `no-cache` makes browsers check for a new version on every visit, so an upload shows up straight away. Unchanged files still come back as a quick "not modified" reply.
- Keep `flutter_service_worker.js` on the server, although the web app no longer uses it. Browsers that opened the site while it did (until December 2026) still have that helper, and its update is what moves them to the new version.

**Deploy script** `/opt/toepwar/deploy.sh`. It deploys the backend and the landing page. It is the same order Render used: migration first, then the new code. That order matters, because new code against an old database fails. For example, every plan grant errors until the Money tab migration has run.

```bash
#!/usr/bin/env bash
set -euo pipefail
cd /opt/toepwar/app
sudo -u toepwar git fetch --quiet origin main
sudo -u toepwar git reset --hard --quiet origin/main
echo "Deploying $(git log -1 --oneline)"

# Backend: dependencies, then the migration (with exactly the service's settings), then the restart
sudo -u toepwar /opt/toepwar/venv/bin/pip install --quiet -r backend/requirements.txt
systemd-run --quiet --wait --pipe --collect --uid=toepwar --gid=toepwar \
  -p EnvironmentFile=/etc/toepwar/backend.env -p WorkingDirectory=/opt/toepwar/app/backend \
  /opt/toepwar/venv/bin/alembic upgrade head
systemctl restart toepwar

# Landing page: no build step, copy it as it is
rsync -a --delete --exclude README.md landing/ /srv/toepwar/landing/
chmod -R a+rX /srv/toepwar/landing

for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8000/ >/dev/null 2>&1 && { echo "Backend is up."; exit 0; }
  sleep 2
done
echo "Backend did not come up. See: journalctl -u toepwar -n 100" >&2; exit 1
```

Start everything:

```bash
chmod 700 /opt/toepwar/deploy.sh
systemctl daemon-reload && systemctl enable toepwar
/opt/toepwar/deploy.sh
systemctl reload caddy
```

From now on:
- **Backend or landing page change:** push to GitHub `main`, then run `ssh toepwar sudo /opt/toepwar/deploy.sh`.
- **Web app or admin panel change:** run the upload script from step 8.

**Update 2026-12-16:** deploys are now automatic on every push to `main`, with a database backup first. See `docs/auto-deploy.md`. The deploy script above is superseded: it now lives in git as `deploy/server/deploy.sh`, installed by hand as `/usr/local/sbin/toepwar-deploy` (run it by hand with `ssh toepwar sudo /usr/local/sbin/toepwar-deploy`). `/opt/toepwar/deploy.sh` is retired. The upload script from step 8 still works.

**Update 2026-12-26: security headers on the live server.** The live Caddyfile uses the `118-27-149-56.sslip.io` names instead of `toepwar.com`. A deploy never touches this file, so do this once by hand. Nothing goes offline: the site keeps running on the old settings until step 4 has checked the new file.

**Before you push these fixes**, look at two things in the admin panel. In **Currencies**, kyat (MMK) must be switched on, because new accounts now start in it. In **Texts**, if you ever changed the "budget has started" text, look at it again after the deploy: your words are now used only for budgets with their own dates (weekly, monthly and yearly budgets have a text each), and words that contain `{period}` are no longer used at all.

1. Sign in, back up the file and open it. If you start again from here later, the first backup is kept:

   ```bash
   ssh toepwar
   [ -e /etc/caddy/Caddyfile.bak-2026-12-26 ] || sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-2026-12-26
   sudo nano /etc/caddy/Caddyfile
   ```

2. At the very top, paste the snippet. If the file starts with a block that has no name (`{ … }`), paste it right below that block:

   ```
   (security_headers) {
   	header {
   		X-Content-Type-Options nosniff
   		X-Frame-Options DENY
   		Referrer-Policy strict-origin-when-cross-origin
   		Strict-Transport-Security "max-age=31536000"
   	}
   }
   ```

3. Type one line, `import security_headers`, as the first line inside each of these three sites. That line is all you type: the rest of this example is shortened (`…`) and only shows where the line goes, so don't paste it over the file.

   ```
   118-27-149-56.sslip.io {
   	import security_headers
   	…

   app.118-27-149-56.sslip.io {
   	import security_headers
   	…

   admin.118-27-149-56.sslip.io {
   	import security_headers
   	…
   ```

   Leave `api.118-27-149-56.sslip.io` as it is: the backend sends these headers itself.

4. Save (Ctrl+O, Enter, Ctrl+X). Then check the file and load it, as one line, so that a file with a mistake is never loaded:

   ```bash
   sudo caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
   ```

   It must say "Valid configuration". If it doesn't, put the old file back at once with the "To go back" line below, and start again from step 1. The sites still work at that moment, but Caddy could not start again with the broken file, for example after a reboot.

5. Check each site. Every address must print four lines, each header once (the API does so after its next deploy):

   ```bash
   for h in "" app. admin. api.; do
     echo "== ${h}118-27-149-56.sslip.io"
     curl -s -o /dev/null -D - "https://${h}118-27-149-56.sslip.io/" | grep -iE "nosniff|x-frame|referrer|strict-transport"
   done
   ```

   Then open the web app and the admin panel once and sign in.

To go back:

```bash
sudo cp /etc/caddy/Caddyfile.bak-2026-12-26 /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

One header outlives that: browsers that have seen `Strict-Transport-Security` insist on https for these addresses for up to a year. If you ever need to undo that too, don't remove the line but send `Strict-Transport-Security "max-age=0"` for a while, which makes each browser forget it on its next visit.

## Step 7. Switch the code to the new addresses (code change)

I'll do this in one commit, which you then push.

**New script `deploy/frontends.ps1`**, which builds the web app and the admin panel and uploads them (shown in step 8).

**Address changes:**
- `admin/src/api.js` and `admin/README.md`: the panel's default API address becomes `https://api.toepwar.com`.
- `backend/config.py` and `backend/email_service.py`: the `PUBLIC_BASE_URL` fallback becomes the new address. The server sets it anyway, but the fallback should not point at Render.
- `landing/index.html`:
  - the `tp-api-base` meta tag becomes `https://api.toepwar.com`;
  - every "Go to app" and "Start free" link becomes `https://app.toepwar.com/`.
- `landing/main.js`: the fallback API address.
- `docs/web-version.md`, `frontend/README.md` and `landing/README.md`: the build and deploy steps for the VPS, replacing the Render ones.

## Step 8. Build and upload the web app and the admin panel

On your laptop, from an up-to-date `main`, run:

```powershell
.\deploy\frontends.ps1 -Server toepwar
```

Add `-Web` or `-Admin` to build and upload just one of them. The script:
1. builds the admin panel with `npm ci` and `npm run build`, using `VITE_API_BASE_URL=https://api.toepwar.com`;
2. builds the web app with `flutter build web --release --dart-define=API_BASE_URL=https://api.toepwar.com`, using the same Flutter 3.32.1 as now;
3. uploads each into a fresh folder on the server, then swaps it in with one rename, so visitors never see a half-uploaded site;
4. keeps the previous version as `/srv/toepwar/<site>.old`, so you can swap back by hand if a build is bad.

```powershell
param(
    [Parameter(Mandatory)] [string] $Server,     # the ssh name from ~/.ssh/config, e.g. toepwar (logs in as ubuntu)
    [switch] $Web,
    [switch] $Admin,
    [string] $Api = 'https://api.toepwar.com'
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
    Write-Host "Uploaded $Name."
}

if ($Admin) {
    Push-Location "$Repo\admin"
    try {
        $env:VITE_API_BASE_URL = $Api
        Invoke-Checked { npm ci }
        Invoke-Checked { npm run build }
    } finally { Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue; Pop-Location }
    Send-Site "$Repo\admin\dist" 'admin'
}

if ($Web) {
    Push-Location "$Repo\frontend"
    try { Invoke-Checked { flutter build web --release "--dart-define=API_BASE_URL=$Api" } }
    finally { Pop-Location }
    Send-Site "$Repo\frontend\build\web" 'web'
}
```

**The Android app:** build again with `--dart-define=API_BASE_URL=https://api.toepwar.com`, then upload it on the admin **App versions** page. Testers on the old build keep talking to Render until they update.

## Step 9. Check it

**On the server:**
- `systemctl status toepwar caddy postgresql`: all three are "active (running)".
- `curl https://api.toepwar.com/` returns `Toe Pwar API … is running`.
- `free -h` after an hour of use: there should be room left. If swap use keeps growing, see "Is C1 enough?" below.
- `journalctl -u toepwar --since "20 min ago" | grep -i tick`: the reminder and insight ticks run every 15 minutes.

**Sites:** each one opens with a valid padlock.
- `https://toepwar.com`:
  - prices, contact icons and the Android download link show;
  - "Go to app" opens `app.toepwar.com`;
  - `www.toepwar.com` redirects to it.
- `https://app.toepwar.com`:
  - register a new account and receive the verification email, then click the link. The link must start with `https://api.toepwar.com`. This also proves the VPS can send mail through Gmail on port 587.
  - Log in, add a transaction, and open the budgets, goals and insights.
  - Reload on an inner page and stay in the app.
  - AI chat: the reply streams in word by word, not all at once.
- `https://admin.toepwar.com`:
  - log in, open the Money tab, and grant a plan;
  - send a broadcast to your own account, and check the push notification arrives on the Android test build;
  - the sign-in lockout sees real addresses: in `journalctl -u toepwar -n 50`, your requests show **your** IP, not `127.0.0.1`.
- **Android test build:** log in and add a transaction.

## Step 10. Turn Render off

After about a week with no problems:

1. On your laptop, keep a final dump of the Render database, in case anything was missed.
2. **Suspend** the Render backend and the three static sites, and remove the custom domains from them; don't delete anything yet. Wait a few days.
3. Then delete them all, plus the Render database. That stops the bill.

**Rolling back before this step** means pointing the DNS records back at Render, or using the onrender addresses. Nothing on Render was touched until now.

---

## Before real users arrive

These are deliberately not part of the move. They must be done before launch.

1. **Backups.** A nightly `pg_dump`, encrypted (for example with `age`), copied off the server with `rclone` (for example to Google Drive). Keep about 14 days, and **test a restore** on a throwaway database once. A copy that sits only on the VPS doesn't count, because it is lost with the VPS.
2. **Uptime alert.** Use a free external check (for example UptimeRobot) on `https://api.toepwar.com/` and `https://app.toepwar.com/` that emails you when they're down.
3. **Log size.** The system log trims itself, but check `journalctl --disk-usage` once; 25 GB of disk is small.
4. ~~**Optional: automatic site builds again.**~~ Done 2026-12-16: see `docs/auto-deploy.md`.

## Is C1 enough?

For development and the first users, yes. Serving three static sites costs Caddy almost nothing. The backend process (about 300 to 500 MB with the AI libraries), PostgreSQL (256 MB of shared memory plus its connections) and Caddy all fit in 2 GB, and swap absorbs spikes. Building the frontends on the laptop is what keeps the server this small.

Move to **C2** when `free -h` shows swap in steady use, or pages get slow while the weekly and monthly insights run. Resizing is done in the Z.com panel; nothing in this setup needs to change for it.
