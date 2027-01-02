#!/usr/bin/env bash
# Once: makes https://toepwar.app/download/ serve the Android app's file from /srv/toepwar/download. A deploy never
# touches that folder. Run by deploy/publish-android.ps1 (as root); doing it again changes nothing.
set -euo pipefail
conf=${CADDYFILE:-/etc/caddy/Caddyfile}
folder=${DOWNLOADS:-/srv/toepwar/download}
owner=${SUDO_USER:-$(id -un)}

[ -d "$folder" ] || install -d -o "$owner" -m 755 "$folder"
if grep -qF 'handle_path /download/*' "$conf"; then
  echo "The download address is already set up."
  exit 0
fi
line='^[[:space:]]*root \* /srv/toepwar/landing[[:space:]]*$'
if [ "$(grep -cE "$line" "$conf")" != 1 ]; then
  echo "The website's part of $conf looks different than expected; nothing was changed." >&2
  exit 1
fi

new=$(mktemp)
trap 'rm -f "$new"' EXIT
while IFS= read -r text || [ -n "$text" ]; do
  printf '%s\n' "$text"
  if [[ $text =~ ^[[:space:]]*root\ \*\ /srv/toepwar/landing[[:space:]]*$ ]]; then
    printf '\t%s\n' \
      '# The Android app, put there by deploy/publish-android.ps1 (docs/android-release.md)' \
      'handle_path /download/* {' \
      "	root * $folder" \
      '	header Content-Type application/vnd.android.package-archive' \
      '	header Content-Disposition attachment' \
      '	file_server' \
      '}'
  fi
done < "$conf" > "$new"

# A mistake must not take the sites down: the new settings are checked before they replace the old ones.
caddy validate --config "$new" --adapter caddyfile > /dev/null 2>&1 || {
  echo "Caddy does not accept the new settings; nothing was changed." >&2
  caddy validate --config "$new" --adapter caddyfile >&2 || true
  exit 1
}
backup="$conf.bak-download-$(date +%Y%m%d-%H%M%S)"
cp -p "$conf" "$backup"
cat "$new" > "$conf"
if ! systemctl reload caddy; then
  cat "$backup" > "$conf"
  systemctl reload caddy || true
  echo "Caddy could not load the new settings; the old ones are back." >&2
  exit 1
fi
echo "The download address is set up. The old settings are in $backup."
