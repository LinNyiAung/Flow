#!/usr/bin/env bash
# The server deploy. Installed by hand as /usr/local/sbin/toepwar-deploy (root:root, 755); see docs/auto-deploy.md.
# GitHub runs it through toepwar-ci-entry; by hand: ssh toepwar sudo /usr/local/sbin/toepwar-deploy
#
# Root never runs code from /opt/toepwar/app: the backend's user (toepwar) can write there, so this script
# itself stays root-installed. Git, pip and the migration run as toepwar; root only copies and restarts.
#
# Order: code, database backup, dependencies, database update, restart, landing page, health check.
# Migration before restart, as Render did: new code against an old database fails.
set -euo pipefail

APP=/opt/toepwar/app
BACKUPS=/var/backups/toepwar
KEEP=10

# One deploy at a time, also when someone runs it by hand during a GitHub deploy
exec 9>/run/toepwar-deploy.lock
flock -w 600 9 || { echo "Another deploy is still running after 10 minutes; nothing was done." >&2; exit 1; }

# 1. Code
sudo -u toepwar git -C "$APP" fetch --quiet origin main
sudo -u toepwar git -C "$APP" reset --hard --quiet origin/main
commit=$(sudo -u toepwar git -C "$APP" log -1 --format=%h)
echo "Deploying $(sudo -u toepwar git -C "$APP" log -1 --oneline)"
# The installed scripts don't update themselves; say so when git has a newer version
for pair in deploy.sh:/usr/local/sbin/toepwar-deploy ci-entry.sh:/usr/local/sbin/toepwar-ci-entry \
            backup.sh:/usr/local/sbin/toepwar-backup; do
  [ "${pair%%:*}" != backup.sh ] || [ -e "${pair#*:}" ] || continue  # backups are set up separately (docs/backups.md)
  # Read as toepwar: root never follows paths inside the checkout
  if ! sudo -u toepwar cat "$APP/deploy/server/${pair%%:*}" | cmp -s - "${pair#*:}"; then
    echo "::warning::${pair#*:} differs from deploy/server/${pair%%:*} in git. Reinstall it (docs/auto-deploy.md, Step 3; the backup script: docs/backups.md, Step 2)."
  fi
done

# 2. Backup of the live database before anything changes it. If it fails, set -e stops the deploy here and
#    the running app is left as it was.
umask 077
install -d -m 700 -o root -g root "$BACKUPS"
rm -f "$BACKUPS"/*.part
backup="$BACKUPS/pre-deploy-$(date -u +%Y%m%d-%H%M%S)-$commit.dump"
sudo -u postgres pg_dump --format=custom toepwar > "$backup.part"
mv "$backup.part" "$backup"
echo "Backup saved: $backup ($(du -h "$backup" | cut -f1))"
ls -1t "$BACKUPS"/pre-deploy-*.dump | tail -n +$((KEEP + 1)) | xargs -r rm -f --
umask 022

# 3. Backend: dependencies, then the migration (with exactly the service's settings), then the restart
sudo -u toepwar /opt/toepwar/venv/bin/pip install --quiet -r "$APP/backend/requirements.txt"
systemd-run --quiet --wait --pipe --collect --unit=toepwar-migrate --uid=toepwar --gid=toepwar \
  -p EnvironmentFile=/etc/toepwar/backend.env -p WorkingDirectory="$APP/backend" \
  /opt/toepwar/venv/bin/alembic upgrade head
systemctl restart toepwar

# 4. Landing page: no build step, copy it as it is. Root doesn't walk the checkout (a symlink there could point
#    anywhere): git exports the committed files as toepwar into a root-only staging folder, anything that isn't a
#    plain file or folder is refused, and only then is it copied into place.
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
sudo -u toepwar git -C "$APP" archive --format=tar HEAD landing | tar -x -C "$stage" --no-same-owner --no-same-permissions
if [ -n "$(find "$stage" ! -type f ! -type d -print -quit)" ]; then
  echo "landing/ contains something other than files and folders; the landing page was not updated." >&2
  exit 1
fi
rsync -a --delete --exclude README.md "$stage/landing/" /srv/toepwar/landing/
chmod -R a+rX /srv/toepwar/landing

# 5. Wait for the backend to answer
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8000/ >/dev/null 2>&1 && { echo "Backend is up."; exit 0; }
  sleep 2
done
echo "Backend did not come up. See: journalctl -u toepwar -n 100" >&2
echo "The database backup from before this deploy is $backup" >&2
exit 1
