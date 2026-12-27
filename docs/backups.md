# Nightly backups outside the server

Every night at 02:00 (Yangon time) the server makes a copy of the whole database, encrypts it and sends it to your Google Drive. If the server is ever lost, you can put everything back on a new one.

- **Encrypted.** Only your private key opens a backup, and that key is not on the server. Keep it in your password manager. **Without it, no backup can be opened by anyone, you included.**
- **Kept for 14 days** on Google Drive, then moved to Drive's trash. The newest 3 also stay on the server.
- **Checked.** After each upload the copy on Drive is compared with the original. An alert ("The nightly backup didn't run") comes by Telegram or email when the last good backup is more than 30 hours old.
- **Limited access.** The server can only see the files it made on your Drive, nothing else.
- **Not included:** the settings and passwords in `/etc/toepwar` and `/etc/caddy/Caddyfile`. Keep a copy of `backend.env` and `firebase.json` in your password manager too; a new server needs them.

Set it up once, after the change is live. It takes about 20 minutes.

## Step 1. Let the server use your Google Drive (in the browser)

rclone, the program that sends the files, needs a Google access key of your own. It's free, and no card is needed. Google moves these pages around now and then, so a button can have a slightly different name.

1. Open <https://console.cloud.google.com/> with the Google account whose Drive should hold the backups. Create a project named `toepwar-backup`.
2. Search for **Google Drive API**, open it and click **Enable**.
3. Open **Google Auth Platform** (also called **OAuth consent screen**) and click **Get started**. App name `Toe Pwar backup`, your own email, audience **External**, then create it.
4. Under **Data Access**, add the scope `https://www.googleapis.com/auth/drive.file`. Don't choose the wider `drive` scope.
5. Under **Audience**, click **Publish app** and confirm. **Don't skip this:** otherwise Google ends the access after 7 days and the backups stop.
6. Under **Clients**, create a client of the type **Desktop app**. Keep the page with the **Client ID** and **Client secret** open for step 3.

## Step 2. Install the script (on the server)

The link to Google in step 3 only works through this kind of connection, so sign in like this:

```powershell
ssh -L 127.0.0.1:53682:127.0.0.1:53682 toepwar
```

Then run `sudo -i` and paste:

```bash
cd /opt/toepwar/app
sudo -u toepwar git log -1 --oneline   # must match the newest commit on GitHub's main
tmp=$(mktemp)
sudo -u toepwar git show HEAD:deploy/server/backup.sh > "$tmp" && install -o root -g root -m 755 "$tmp" /usr/local/sbin/toepwar-backup
rm -f "$tmp"
```

## Step 3. Set it up (on the server)

```bash
toepwar-backup setup
```

1. It shows the **private key** once. Save it in your password manager, then type `SAVED`.
2. It asks for the Client ID and the Client secret from step 1.
3. It prints a link that starts with `http://127.0.0.1:53682/`. Open it in the browser on your laptop, choose the same Google account and allow access. If Google says it hasn't verified the app, that's because the app is your own: choose **Advanced**, then **Go to Toe Pwar backup**.
4. It switches the nightly timer on and makes the first backup. The last lines are "Backup sent: ..." and "Done."

If it stops halfway, run it again: finished steps are skipped.

## Step 4. Prove that a backup can be put back (on the server)

```bash
toepwar-backup test-restore
```

Paste the private key when it asks. The script fetches the newest backup from Google Drive, opens it, restores it next to the live database, shows how many people and entries are in it, and removes the test copy. The app keeps running and isn't touched. Do this once now, and again every few months.

## Day to day

- `toepwar-backup status`: the last good backup, and what is on Google Drive.
- `toepwar-backup run`: an extra backup right now.
- `journalctl -u toepwar-backup -n 50`: why one failed.
- `systemctl list-timers toepwar-backup`: when the next one runs.

If the script changes in git later, install it again with step 2. A deploy never does that by itself.

## If the server is lost

1. Set up a new server with `docs/hosting-zcom-move.md`, steps 1 to 4, with an empty database `toepwar`, and put your saved `backend.env` and `firebase.json` back.
2. Download the newest `nightly-….dump.age` from the `toepwar-backups` folder on Google Drive, and copy it to the new server.
3. On the new server, as root:

   ```bash
   apt-get install -y age
   systemctl stop toepwar 2>/dev/null
   sudo -u postgres dropdb --if-exists --force toepwar && sudo -u postgres createdb -O toepwar toepwar
   read -rsp "Private key: " key; echo
   age -d -i <(printf '%s\n' "$key") nightly-….dump.age | sudo -u postgres pg_restore --exit-on-error -d toepwar
   unset key
   ```

4. Continue with step 5 onwards, then set the backups up again with this page.

At most one day of entries is lost: what was added after the last 02:00 backup.
