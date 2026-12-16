#!/usr/bin/env bash
# The ONLY thing GitHub's deploy key may run on the server. Installed once by hand as /opt/toepwar/ci-entry.sh
# (root-owned, so a push cannot widen what the key may do) and named in ~ubuntu/.ssh/authorized_keys as
#   command="/opt/toepwar/ci-entry.sh",restrict ssh-ed25519 AAAA... github-deploy
# See docs/auto-deploy.md. It accepts exactly three commands:
#   deploy          run /opt/toepwar/deploy.sh (backup, database update, restart)
#   upload admin    read a .tar.gz of the admin panel's build from stdin and swap it in
#   upload web      the same for the web app
set -euo pipefail

cmd="${SSH_ORIGINAL_COMMAND:-}"
case "$cmd" in
  deploy)
    exec sudo -n /opt/toepwar/deploy.sh
    ;;
  "upload admin" | "upload web")
    site="${cmd#upload }"
    base="/srv/toepwar/$site"
    rm -rf "$base.new"
    mkdir "$base.new"
    # GNU tar refuses members with ".." and strips leading "/", so the upload stays inside $base.new
    tar -xzf - -C "$base.new" --no-same-owner --no-same-permissions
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
