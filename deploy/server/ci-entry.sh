#!/usr/bin/env bash
# The ONLY thing GitHub's deploy key may run on the server. Installed by hand as /usr/local/sbin/toepwar-ci-entry
# (root:root, 755, in a root-owned folder, so neither a push nor the backend's user can change what the key may do)
# and named in ~ubuntu/.ssh/authorized_keys as
#   command="/usr/local/sbin/toepwar-ci-entry",restrict ssh-ed25519 AAAA... github-deploy
# See docs/auto-deploy.md. It accepts exactly three commands:
#   deploy          run /usr/local/sbin/toepwar-deploy (code, backup, database update, restart)
#   upload admin    read a .tar.gz of the admin panel's build from stdin and swap it in
#   upload web      the same for the web app
set -euo pipefail

cmd="${SSH_ORIGINAL_COMMAND:-}"
case "$cmd" in
  deploy)
    # The deploy runs as its own systemd unit, so a dropped connection or a cancelled GitHub run can't stop it
    # halfway (say, between the database update and the restart). Its output is shown when it ends.
    since=$(date '+%Y-%m-%d %H:%M:%S')
    rc=0
    sudo -n systemd-run --quiet --wait --collect --unit=toepwar-deploy /usr/local/sbin/toepwar-deploy || rc=$?
    # Let the journal take in the unit's last lines before reading them
    sudo -n journalctl --sync || true
    # The database update runs in a unit of its own (systemd-run in deploy.sh), so its lines aren't filed under
    # toepwar-deploy.service; they do carry the toepwar-deploy tag. Show lines matching either.
    sudo -n journalctl _SYSTEMD_UNIT=toepwar-deploy.service + SYSLOG_IDENTIFIER=toepwar-deploy \
      --since="$since" --output=cat --no-pager || true
    exit "$rc"
    ;;
  "upload admin" | "upload web")
    site="${cmd#upload }"
    base="/srv/toepwar/$site"
    rm -rf "$base.new"
    mkdir "$base.new"
    # GNU tar refuses members with ".." and strips leading "/", so the files land inside $base.new
    tar -xzf - -C "$base.new" --no-same-owner --no-same-permissions
    # Plain files and folders only: a symlink could make the web server serve files from elsewhere
    if [ -n "$(find "$base.new" ! -type f ! -type d -print -quit)" ]; then
      rm -rf "$base.new"
      echo "The $site upload contains something other than files and folders; nothing was changed." >&2
      exit 1
    fi
    if [ ! -f "$base.new/index.html" ]; then
      rm -rf "$base.new"
      echo "The $site upload has no index.html; nothing was changed." >&2
      exit 1
    fi
    chmod -R a+rX "$base.new"
    # Same swap as deploy/frontends.ps1: the previous version stays as <site>.old for a swap back by hand
    rm -rf "$base.old"
    if [ -e "$base" ]; then mv "$base" "$base.old"; fi
    mv "$base.new" "$base"
    echo "Uploaded $site."
    ;;
  *)
    echo "Refused: this key can only deploy the server or upload the admin panel or web app." >&2
    exit 1
    ;;
esac
