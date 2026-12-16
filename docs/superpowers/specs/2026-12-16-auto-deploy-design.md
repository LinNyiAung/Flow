# Auto-deploy to the VPS — short design

## Why
Every push to `main` should go live without the owner typing the deploy by hand: the server (`ssh toepwar sudo /opt/toepwar/deploy.sh`) and the web app and admin panel (`deploy/frontends.ps1` on the laptop). The owner chose GitHub doing it (Option 1), with a database backup before each deploy.

## Approaches considered
1. **GitHub Actions logs into the VPS after each push (chosen).** It covers server, landing, admin and web app in one ordered run, shows a log per deploy and emails on failure. It costs one restricted SSH key stored as a GitHub secret.
2. **The VPS checks GitHub every couple of minutes.** No new key, nothing new can log in. But it covers only the server and landing page: a 2 GB VPS can't build the Flutter web app, so the laptop upload stays. Failures show only in the server's logs.
3. A webhook listener on the VPS: more moving parts than 1, no gain. Dropped.

## Goals
- Push to `main` → server deploy → admin build + upload → web build + upload, in that order. A later step runs only if the earlier one worked.
- A "Run workflow" button on GitHub for a manual re-deploy.
- Before every database update: a `pg_dump` of the live database, kept on the server (last 10). If the backup fails, nothing is deployed.
- Two pushes close together never deploy at the same time; the second waits.

## Non-goals
- Running the test suites on GitHub (they need the local stub and Postgres; the owner keeps running them locally before pushing).
- Off-server backups (still the pre-launch item in docs/hosting-zcom-move.md).
- Deploying branches other than `main`.
- The domain change (still waits on the owner buying the domain).

## Anti-goals
- A key that can do anything other than deploy. The GitHub key can only run one entry script on the VPS, which accepts exactly three commands: deploy the server, upload the admin panel, upload the web app.
- Any secret in the repo or in chat. The owner makes the key on the laptop and pastes it into GitHub by hand.

## Design (builder's calls marked "call")
- **Files in the repo**
  - `.github/workflows/deploy.yml` — three jobs: `server`, `admin` (needs server), `web` (needs admin). `concurrency: deploy` without cancelling.
  - `deploy/server/deploy-steps.sh` — the body of today's deploy.sh, now versioned, with the backup step added before `alembic upgrade head`.
  - `deploy/server/ci-entry.sh` — the only thing the GitHub key may run. It reads `SSH_ORIGINAL_COMMAND`: `deploy` → `sudo /opt/toepwar/deploy.sh`; `upload admin` / `upload web` → reads a `.tar.gz` from stdin into `/srv/toepwar/<site>.new`, then swaps it in as frontends.ps1 does (keeps `<site>.old`). Anything else is refused.
  - `docs/auto-deploy.md` — the owner's one-time setup steps.
- **On the server (one-time, by the owner)**: `/opt/toepwar/deploy.sh` becomes a small stub: fetch + reset to `origin/main`, then run `deploy/server/deploy-steps.sh` from the fresh checkout. So future changes to the steps come through git (call). The GitHub public key goes into `~ubuntu/.ssh/authorized_keys` with `command="/opt/toepwar/app/deploy/server/ci-entry.sh",restrict` (call: the ubuntu user, because it already owns `/srv/toepwar/web` and `/admin` and has sudo).
- **Backup** (call): `sudo -u postgres pg_dump --format=custom toepwar` to `/var/backups/toepwar/pre-deploy-<UTC time>-<commit>.dump`, folder readable by root only, newest 10 kept.
- **GitHub settings** (owner): secret `DEPLOY_SSH_KEY` (private key), secret `DEPLOY_KNOWN_HOSTS` (the server's host key line, so GitHub refuses an impostor server), variable `DEPLOY_HOST` = `118.27.149.56`, variable `API_BASE_URL` = `https://api.118-27-149-56.sslip.io` (later `https://api.toepwar.com`).
- **Build versions** (call): Flutter 3.32.1 stable and Node 22, the laptop's versions, so GitHub builds what the laptop builds.
- **Order of turning it on**: owner does the server and GitHub setup first, then pushes. A push before the secrets exist just fails the run harmlessly.

## Left to the builder
Exact YAML, script wording, error messages, the GitHub action versions.

## Changes after review (2026-12-16)
A code review and an automatic security check changed these calls:
- Root never runs code from `/opt/toepwar/app`, because the backend's user can write there. So the deploy steps are no longer run from git. `deploy/server/deploy.sh` holds them all and is installed by hand as `/usr/local/sbin/toepwar-deploy`. `ci-entry.sh` is installed the same way as `/usr/local/sbin/toepwar-ci-entry`, in a folder only root can change; `/opt/toepwar` is the toepwar user's home. A deploy prints a GitHub warning when git has a newer copy of either script.
- The secrets sit in a GitHub Environment `production` that only `main` may use, and the job only runs on `main`.
- The builds run first, while there is no key on the machine. Every action is pinned to a commit. The run stops without deploying if `main` has moved past its commit. That way the server and the sites never end up on different versions.
- The server deploy runs as its own systemd unit, under a lock. A dropped connection can't stop it halfway, and a deploy run by hand can't overlap it.
- Uploads that contain anything other than files and folders are refused. The landing copy skips symlinks.
- Restoring a backup drops and recreates the database before restoring. `--clean` can't undo tables that a migration added.