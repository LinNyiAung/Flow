#!/usr/bin/env bash
# The server deploy, kept in git. /opt/toepwar/deploy.sh (deploy/server/deploy.sh) runs it as root right after
# resetting /opt/toepwar/app to origin/main, so a change here takes effect from the next deploy.
#
# Order: database backup, dependencies, database update, restart, landing page, health check.
# Migration before restart, as Render did: new code against an old database fails.
set -euo pipefail
umask 077

APP=/opt/toepwar/app
BACKUPS=/var/backups/toepwar
KEEP=10

cd "$APP"
commit=$(sudo -u toepwar git -C "$APP" log -1 --format=%h)
echo "Deploying $(sudo -u toepwar git -C "$APP" log -1 --oneline)"

# 1. Backup of the live database before anything changes it. If it fails, set -e stops the deploy here
#    and the running app is left as it was.
install -d -m 700 -o root -g root "$BACKUPS"
backup="$BACKUPS/pre-deploy-$(date -u +%Y%m%d-%H%M%S)-$commit.dump"
sudo -u postgres pg_dump --format=custom toepwar > "$backup.part"
mv "$backup.part" "$backup"
echo "Backup saved: $backup ($(du -h "$backup" | cut -f1))"
# Keep the newest $KEEP backups
ls -1t "$BACKUPS"/pre-deploy-*.dump | tail -n +$((KEEP + 1)) | xargs -r rm -f --

# 2. Backend: dependencies, then the migration (with exactly the service's settings), then the restart
sudo -u toepwar /opt/toepwar/venv/bin/pip install --quiet -r backend/requirements.txt
systemd-run --quiet --wait --pipe --collect --uid=toepwar --gid=toepwar \
  -p EnvironmentFile=/etc/toepwar/backend.env -p WorkingDirectory="$APP/backend" \
  /opt/toepwar/venv/bin/alembic upgrade head
systemctl restart toepwar

# 3. Landing page: no build step, copy it as it is
umask 022
rsync -a --delete --exclude README.md landing/ /srv/toepwar/landing/
chmod -R a+rX /srv/toepwar/landing

# 4. Wait for the backend to answer
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8000/ >/dev/null 2>&1 && { echo "Backend is up."; exit 0; }
  sleep 2
done
echo "Backend did not come up. See: journalctl -u toepwar -n 100" >&2
echo "The database backup from before this deploy is $backup" >&2
exit 1
