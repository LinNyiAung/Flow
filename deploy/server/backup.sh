#!/usr/bin/env bash
# The nightly off-server backup. Installed by hand as /usr/local/sbin/toepwar-backup (root:root, 755) with its timer;
# see docs/backups.md.
#   toepwar-backup setup         once: tools, encryption key, Google Drive, the timer, and a first backup
#   toepwar-backup run           what the timer does every night at 02:00 in Yangon
#   toepwar-backup status        the last good backup and what is on Google Drive
#   toepwar-backup test-restore  fetch the newest backup, open it with the private key and restore it next to the live
#                                database, count what is in it, and remove it again
#
# The database holds everything the app stores; there are no uploaded files. The copy is encrypted before it leaves the
# server, for a key whose private half is NOT on the server: whoever gets into the server or the Google account can't
# read old backups, and without that private key nobody can, the owner included.
set -euo pipefail
umask 077

ETC=${BACKUP_ETC:-/etc/toepwar}
LOCAL=${BACKUP_LOCAL:-/var/backups/toepwar/nightly}
STATE=${BACKUP_STATE:-/var/lib/toepwar-backup}      # last-ok: read by the app (backend/server_info.py) for its alert
DEPLOY_LOCK=${BACKUP_DEPLOY_LOCK:-/run/toepwar-deploy.lock}
LOCK=${BACKUP_LOCK:-/run/toepwar-backup.lock}
RECIPIENTS=$ETC/backup-recipients.txt               # the public key
RCLONE_CONF=$ETC/rclone.conf                        # access to the backup folder only (scope drive.file)
REMOTE=gdrive:toepwar-backups
DB=toepwar
TEST_DB=toepwar_restore_test
KEEP_REMOTE=14d                                     # then Google Drive's trash
KEEP_LOCAL=3

rc() { rclone --config "$RCLONE_CONF" "$@"; }
die() { echo "$*" >&2; exit 1; }
newest() { rc lsf --files-only --include 'nightly-*.dump.age' "$REMOTE" | sort | tail -n 1; }

# What a broken-off run left: unencrypted dumps and half-written files
clean_up() { rm -f -- "${LOCAL:?}"/nightly-*.dump "${LOCAL:?}"/nightly-*.part; }

run() {
  [ -s "$RECIPIENTS" ] && [ -s "$RCLONE_CONF" ] || die "Not set up yet: run toepwar-backup setup (docs/backups.md)."
  exec 8>"$LOCK"
  flock -n 8 || die "Another backup is running; nothing was done."
  install -d -m 700 "$LOCAL"
  install -d -m 755 "$STATE"
  clean_up
  trap clean_up EXIT
  local name plain sealed
  name="nightly-$(date -u +%Y%m%d-%H%M%S).dump"
  plain="$LOCAL/$name"
  sealed="$plain.age"

  # Never while a deploy changes the database: the deploy's own lock, given back as soon as the dump is taken.
  exec 9>"$DEPLOY_LOCK"
  flock -w 1800 9 || die "A deploy was still running after 30 minutes; no backup was made."
  sudo -u postgres pg_dump --format=custom "$DB" > "$plain"
  exec 9>&-

  # A dump that was cut short has no readable table of contents. (No grep -q: it would close the pipe early.)
  pg_restore --list "$plain" | grep 'TABLE DATA public users ' > /dev/null \
    || die "The dump can't be read back; nothing was sent."
  age -R "$RECIPIENTS" -o "$sealed.part" "$plain"
  mv "$sealed.part" "$sealed"
  clean_up

  # Sent, then compared (size and checksum) with what Google Drive says it has.
  rc copyto "$sealed" "$REMOTE/$name.age"
  rc check --one-way --include "$name.age" "$LOCAL" "$REMOTE" || die "The copy on Google Drive differs from ours."
  printf '%s %s %s\n' "$(date +%s)" "$(stat -c %s "$sealed")" "$name.age" > "$STATE/last-ok.part"
  chmod 644 "$STATE/last-ok.part"
  mv "$STATE/last-ok.part" "$STATE/last-ok"
  echo "Backup sent: $name.age ($(du -h "$sealed" | cut -f1))"

  # Old ones go only after a good new one. Failing to tidy up is not a failed backup.
  ls -1t "$LOCAL"/nightly-*.dump.age | tail -n +$((KEEP_LOCAL + 1)) | xargs -r rm -f --
  rc delete --min-age "$KEEP_REMOTE" --include 'nightly-*.dump.age' "$REMOTE" \
    || echo "Could not remove old backups from Google Drive; the next night tries again." >&2
}

status() {
  if [ -s "$STATE/last-ok" ]; then
    local at size name
    read -r at size name < "$STATE/last-ok"
    echo "Last good backup: $(TZ=Asia/Yangon date -d "@$at" '+%-d %b %Y, %H:%M') Yangon time, $name ($((size / 1024)) KB)"
  else
    echo "No backup has been sent yet."
  fi
  echo "On Google Drive:"
  rc lsf --files-only --format ps --separator '  ' --include 'nightly-*.dump.age' "$REMOTE" | sort
}

drop_test() { sudo -u postgres dropdb --if-exists --force "$TEST_DB"; }

test_restore() {
  local name key counts
  name=$(newest)
  [ -n "$name" ] || die "There is no backup on Google Drive."
  echo "Newest backup: $name"
  # Read from the keyboard, never written to the disk and not shown while typing.
  read -rsp "Paste the private key (AGE-SECRET-KEY-1...), then Enter: " key
  echo
  [[ "$key" == AGE-SECRET-KEY-* ]] || die "That is not a private key (it starts with AGE-SECRET-KEY-)."
  drop_test
  trap drop_test EXIT
  sudo -u postgres createdb "$TEST_DB"
  rc cat "$REMOTE/$name" | age -d -i <(printf '%s\n' "$key") \
    | sudo -u postgres pg_restore --exit-on-error --no-owner --no-acl -d "$TEST_DB"
  counts="SELECT (SELECT count(*) FROM users) || ' people, ' || (SELECT count(*) FROM transactions) || ' entries, version ' || (SELECT version_num FROM alembic_version)"
  echo "In the backup:        $(sudo -u postgres psql -XAtq -d "$TEST_DB" -c "$counts")"
  echo "In the live database: $(sudo -u postgres psql -XAtq -d "$DB" -c "$counts")"
  echo "The backup can be restored. The test copy is removed now."
}

setup() {
  local id secret answer pair
  # Can be run again after a broken-off setup: what is done already is skipped.
  apt-get install -y -q age rclone > /dev/null
  mkdir -p "$ETC"

  if [ ! -s "$RECIPIENTS" ]; then
    pair=$(age-keygen 2> /dev/null)
    echo
    echo "This is the private key. It is shown ONCE and is not kept on this server:"
    echo
    printf '%s\n' "$pair" | grep '^AGE-SECRET-KEY-'
    echo
    echo "Save it in your password manager now. Without it no backup can ever be opened."
    read -rp "Type SAVED when you have it: " answer
    [ "$answer" = SAVED ] || die "Stopped. No key was kept; run setup again for a new one."
    printf '%s\n' "$pair" | sed -n 's/^# public key: //p' > "$RECIPIENTS.part"
    [ -s "$RECIPIENTS.part" ] || die "age-keygen gave no public key."
    mv "$RECIPIENTS.part" "$RECIPIENTS"
    unset pair
    clear 2> /dev/null || true   # so the key doesn't stay on the screen
  fi

  if ! rc lsd gdrive: > /dev/null 2>&1; then
    echo "Google Drive: paste the two values from the Google page (docs/backups.md, step 1)."
    read -rp "Client ID: " id
    read -rsp "Client secret (not shown): " secret
    echo
    echo "Now open the http://127.0.0.1:53682/... link that appears below in the browser on your laptop, and allow access."
    rc config create gdrive drive "client_id=$id" "client_secret=$secret" scope=drive.file > /dev/null
    rc lsd gdrive: > /dev/null || die "Google Drive doesn't answer; run setup again."
  fi
  rc mkdir "$REMOTE"

  cat > /etc/systemd/system/toepwar-backup.service <<'UNIT'
[Unit]
Description=Toe Pwar nightly off-server backup
Wants=network-online.target
After=network-online.target postgresql.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/toepwar-backup run
TimeoutStartSec=2h
# The app comes first: the backup takes what processor and disk time is left
Nice=15
CPUWeight=20
IOSchedulingClass=idle
UNIT
  cat > /etc/systemd/system/toepwar-backup.timer <<'UNIT'
[Unit]
Description=Toe Pwar nightly backup at 02:00 in Yangon

[Timer]
OnCalendar=*-*-* 02:00:00 Asia/Yangon
Persistent=true

[Install]
WantedBy=timers.target
UNIT
  chmod 644 /etc/systemd/system/toepwar-backup.service /etc/systemd/system/toepwar-backup.timer
  systemctl daemon-reload
  systemctl enable --quiet --now toepwar-backup.timer
  echo "Making the first backup..."
  run
  echo "Done. Next: toepwar-backup test-restore"
}

case "${1:-}" in
  setup) setup ;;
  run) run ;;
  status) status ;;
  test-restore) test_restore ;;
  *) die "Usage: toepwar-backup setup | run | status | test-restore" ;;
esac
