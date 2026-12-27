#!/usr/bin/env bash
# The nightly off-server backup. Installed by hand as /usr/local/sbin/toepwar-backup (root:root, 755) with its timer;
# see docs/backups.md.
#   toepwar-backup setup         once: tools, encryption key, Google Drive, the timer, and a first backup
#   toepwar-backup run           what the timer does every night at 02:00 in Yangon
#   toepwar-backup run smaller   the same, when the database really did become much smaller (see run below)
#   toepwar-backup status        the last good backup and what is on Google Drive
#   toepwar-backup test-restore  fetch the newest backup, open it with the private key and restore it next to the live
#                                database, count what is in it, and remove it again
#
# The database holds everything the app stores; there are no uploaded files. The copy is encrypted before it leaves the
# server, for a key whose private half is NOT on the server: whoever gets into the Google account can't read the
# backups, and without that private key nobody can, the owner included. (The server itself holds the live database.)
set -euo pipefail
umask 077
cd /   # the database user may not enter /root

ETC=${BACKUP_ETC:-/etc/toepwar}
LOCAL=${BACKUP_LOCAL:-/var/backups/toepwar/nightly}
STATE=${BACKUP_STATE:-/var/lib/toepwar-backup}      # last-ok, set-up: read by the app (backend/server_info.py) for its alert
DEPLOY_LOCK=${BACKUP_DEPLOY_LOCK:-/run/toepwar-deploy.lock}
LOCK=${BACKUP_LOCK:-/run/toepwar-backup.lock}
RECIPIENTS=$ETC/backup-recipients.txt               # the public key
RCLONE_CONF=$ETC/rclone.conf                        # access to the backup folder only (scope drive.file)
REMOTE=gdrive:toepwar-backups
DB=toepwar
TEST_DB=toepwar_restore_test
KEEP_DAYS=14                                        # then Google Drive's trash
KEEP_REMOTE=7                                       # but never fewer than this, however old
KEEP_LOCAL=3

rc() { rclone --config "$RCLONE_CONF" "$@"; }
die() { echo "$*" >&2; exit 1; }
newest() { rc lsf --files-only --include 'nightly-*.dump.age' "$REMOTE" | sort | tail -n 1; }

ask() { sudo -u postgres psql -XAtq -d "$1" -c "$2"; }

# The live database is on the same disk: a full disk would stop the app.
need_space() {
  local free size
  free=$(df --output=avail -B1 "$1" | tail -n 1)
  size=$(ask "$DB" "SELECT pg_database_size(current_database())")
  [ "$free" -gt $((2 * size + 1073741824)) ] \
    || die "Too little free disk space: $((free / 1048576)) MB. Nothing was done."
}

# What a broken-off run left: unencrypted dumps and half-written files
clean_up() { rm -f -- "${LOCAL:?}"/nightly-*.dump "${LOCAL:?}"/nightly-*.part; }

run() {
  local smaller=${1:-}
  [ -z "$smaller" ] || [ "$smaller" = smaller ] || die "Usage: toepwar-backup run [smaller]"
  [ -s "$RECIPIENTS" ] && [ -s "$RCLONE_CONF" ] || die "Not set up yet: run toepwar-backup setup (docs/backups.md)."
  exec 8>"$LOCK"
  flock -n 8 || die "Another backup is running; nothing was done."
  install -d -m 700 "$LOCAL"
  install -d -m 755 "$STATE"
  clean_up
  trap clean_up EXIT
  need_space "$LOCAL"
  local name plain sealed at size last_size old cutoff
  name="nightly-$(date -u +%Y%m%d-%H%M%S).dump"
  plain="$LOCAL/$name"
  sealed="$plain.age"

  # Never while a deploy changes the database: the deploy's own lock, given back as soon as the dump is taken.
  exec 9>"$DEPLOY_LOCK"
  flock -w 1800 9 || die "A deploy was still running after 30 minutes; no backup was made."
  sudo -u postgres pg_dump --format=custom --lock-wait-timeout=10min "$DB" > "$plain"
  exec 9>&-

  # Read back from the first byte to the last: the table of contents is at the start, also in a dump that was cut short.
  # (No grep -q: it would close the pipe early.)
  pg_restore --list "$plain" | grep 'TABLE DATA public users ' > /dev/null \
    && pg_restore -f /dev/null "$plain" \
    || die "The dump can't be read back; nothing was sent."
  # A database that lost its contents must not push the good backups out: stop, so that the alert comes.
  [ "$(ask "$DB" "SELECT EXISTS (SELECT 1 FROM users)")" = t ] || die "The database has no people in it; nothing was sent."
  age -R "$RECIPIENTS" -o "$sealed.part" "$plain"
  mv "$sealed.part" "$sealed"
  clean_up
  size=$(stat -c %s "$sealed")
  last_size=0
  if [ -s "$STATE/last-ok" ]; then read -r at last_size old < "$STATE/last-ok"; fi
  if [ -z "$smaller" ] && [[ "$last_size" =~ ^[0-9]+$ ]] && [ "$last_size" -gt 1048576 ] && [ $((size * 2)) -lt "$last_size" ]; then
    rm -f -- "$sealed"
    die "This backup is less than half as big as the last one ($((size / 1024)) KB, was $((last_size / 1024)) KB); nothing was sent. If the database really is that much smaller now: toepwar-backup run smaller"
  fi

  # Sent, then compared (size and checksum) with what Google Drive says it has.
  rc copyto "$sealed" "$REMOTE/$name.age"
  rc check --one-way --include "$name.age" "$LOCAL" "$REMOTE" || {
    rc deletefile "$REMOTE/$name.age" || true   # never the newest one there
    die "The copy on Google Drive differs from ours."
  }
  printf '%s %s %s\n' "$(date +%s)" "$size" "$name.age" > "$STATE/last-ok.part"
  chmod 644 "$STATE/last-ok.part"
  mv "$STATE/last-ok.part" "$STATE/last-ok"
  echo "Backup sent: $name.age ($(du -h "$sealed" | cut -f1))"

  # Old ones go only after a good new one. Failing to tidy up is not a failed backup.
  ls -1t "$LOCAL"/nightly-*.dump.age | tail -n +$((KEEP_LOCAL + 1)) | xargs -r rm -f --
  # The name says when it was made.
  cutoff="nightly-$(date -u -d "$KEEP_DAYS days ago" +%Y%m%d-%H%M%S).dump.age"
  rc lsf --files-only --include 'nightly-*.dump.age' "$REMOTE" | sort | head -n -"$KEEP_REMOTE" \
    | while read -r old; do if [[ "$old" < "$cutoff" ]]; then rc deletefile "$REMOTE/$old" < /dev/null; fi; done \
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
  need_space "$LOCAL"
  sudo -u postgres createdb -O "$DB" "$TEST_DB"
  rc cat "$REMOTE/$name" | age -d -i <(printf '%s\n' "$key") \
    | sudo -u postgres pg_restore --exit-on-error -d "$TEST_DB"
  counts="SELECT (SELECT count(*) FROM users) || ' people, ' || (SELECT count(*) FROM transactions) || ' entries, version ' || (SELECT version_num FROM alembic_version)"
  echo "In the backup:        $(ask "$TEST_DB" "$counts")"
  echo "In the live database: $(ask "$DB" "$counts")"
  echo "(The live one can be a little ahead: it has what was added since.)"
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
    echo "Then copy it back FROM the password manager and paste it here, to prove that it was saved whole."
    read -rsp "Private key (not shown), then Enter: " answer
    echo
    # Kept only when the saved key is the one that opens what this public key closes
    printf '%s\n' "$pair" | sed -n 's/^# public key: //p' > "$RECIPIENTS.part"
    [ -s "$RECIPIENTS.part" ] || die "age-keygen gave no public key."
    if [ "$(printf '%s\n' "${answer//[[:space:]]/}" | age-keygen -y 2> /dev/null)" != "$(cat "$RECIPIENTS.part")" ]; then
      rm -f -- "$RECIPIENTS.part"
      die "That is not the key shown above. It was not kept: throw it away and run setup again for a new one."
    fi
    mv "$RECIPIENTS.part" "$RECIPIENTS"
    unset pair answer
    clear 2> /dev/null || true   # so the key doesn't stay on the screen
  fi

  if ! rc lsd gdrive: > /dev/null 2>&1; then
    echo "Google Drive: paste the two values from the Google page (docs/backups.md, step 1)."
    read -rp "Client ID: " id
    read -rsp "Client secret (not shown): " secret
    echo
    [ -n "$id" ] && [ -n "$secret" ] || die "Both are needed; run setup again."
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
StartLimitIntervalSec=12h
StartLimitBurst=4

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/toepwar-backup run
TimeoutStartSec=2h
# The network or Google can be away for a moment: up to three more tries
Restart=on-failure
RestartSec=30min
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
  # From now on the app expects a backup, also when the very first one fails.
  install -d -m 755 "$STATE"
  [ -s "$STATE/set-up" ] || date +%s > "$STATE/set-up"
  chmod 644 "$STATE/set-up"
  systemctl daemon-reload
  systemctl enable --quiet --now toepwar-backup.timer
  echo "Making the first backup..."
  run
  echo "Done. Next: toepwar-backup test-restore"
}

case "${1:-}" in
  setup) setup ;;
  run) run "${2:-}" ;;
  status) status ;;
  test-restore) test_restore ;;
  *) die "Usage: toepwar-backup setup | run [smaller] | status | test-restore" ;;
esac
