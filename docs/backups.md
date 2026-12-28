# Nightly backups outside the server

Every night at 02:00 (Yangon time) the server makes a copy of the whole database, encrypts it and sends it to your Google Drive. If the server is ever lost, you can put everything back on a new one.

- **Encrypted.** Only your private key opens a backup, and that key is not on the server. Keep it in your password manager. **Without it, no backup can be opened by anyone, you included.**
- **Kept for 14 days** on Google Drive, then moved to Drive's trash, which Google empties after 30 days. The newest 7 always stay, however old they are. The newest 3 are also on the server.
- **Checked.** The copy is read back before it is sent, and compared with the original after the upload. If the network is down, it tries three more times that night. An alert ("The nightly backup didn't run") comes by Telegram or email when there has been no good backup for more than 30 hours.
- **Careful with a damaged database.** A backup with no people in it, or one less than half as big as the last, is not sent, so it can't push the good ones out. You get the alert instead.
- **Limited access.** The server can only see the files it made on your Drive, nothing else.
- **Not included:** the server's own settings. Save them yourself, see below.

Set it up once, after the change is live. It takes about 20 minutes. Steps 2 to 4 and everything under "Day to day" run on the server **as root**: sign in, then run `sudo -i` first.

## What to keep in your password manager

| What | Where it comes from |
|---|---|
| The **private key** (`AGE-SECRET-KEY-1...`) | Step 3 shows it once |
| The Google **Client ID** and **Client secret** | Step 1. Google shows the secret only once, and only this pair can see the backups it made |
| The server's settings | On the server, as root: `cat /etc/toepwar/backend.env` |
| The Firebase key | `cat /etc/toepwar/firebase.json` |
| The web server's settings (no secrets in it) | `cat /etc/caddy/Caddyfile` |

Copy each one whole. Save the last three again whenever you change them. They are secrets: don't send them by chat or email.

## Step 1. Let the server use your Google Drive (in the browser)

rclone, the program that sends the files, needs a Google access key of your own. It's free, and no card is needed. Google moves these pages around now and then, so a button can have a slightly different name.

1. Open <https://console.cloud.google.com/> with the Google account whose Drive should hold the backups. Create a project named `toepwar-backup`.
2. Search for **Google Drive API**, open it and click **Enable**.
3. Open **Google Auth Platform** (also called **OAuth consent screen**) and click **Get started**. App name `Toe Pwar backup`, your own email, audience **External**, then create it.
4. Under **Data Access**, add the scope `https://www.googleapis.com/auth/drive.file`. Don't choose the wider `drive` scope.
5. Under **Audience**, click **Publish app** and confirm. **Don't skip this:** otherwise Google ends the access after 7 days and the backups stop.

   If the button is grey, Google first wants a home page, a privacy policy address and your own domain under **Branding**. Toe Pwar has no privacy policy page and no domain of its own yet, so stop here and get those first (you need both for the launch anyway).
6. Under **Clients**, create a client of the type **Desktop app**. Save the **Client ID** and **Client secret** in your password manager; step 3 asks for them.

## Step 2. Install the script (on the server)

The link to Google in step 3 only works through this kind of connection, so sign in like this:

```powershell
ssh -L 127.0.0.1:53682:127.0.0.1:53682 toepwar
```

Run `sudo -i`, then paste:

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

1. It shows the **private key** once. Save it in your password manager. Then copy it back from there and paste it, so the script can check that it was saved whole.
2. It asks for the Client ID and the Client secret from step 1.
3. It prints a link that starts with `http://127.0.0.1:53682/`. Open it in the browser on your laptop, choose the same Google account and allow access. If Google says it hasn't verified the app, that's because the app is your own: choose **Advanced**, then **Go to Toe Pwar backup**.
4. It switches the nightly timer on and makes the first backup. The last lines are "Backup sent: ..." and "Done."

If it stops halfway, run it again: finished steps are skipped.

## Step 4. Prove that a backup can be put back (on the server)

```bash
toepwar-backup test-restore
```

Paste the private key when it asks. The script fetches the newest backup from Google Drive, opens it, restores it next to the live database, shows how many people and entries are in it, and removes the test copy. The live numbers next to them can be a little higher, because of what was added since the backup. The app keeps running and isn't touched. Do this once now, and again every few months.

## Day to day

- `toepwar-backup status`: the last good backup, and what is on Google Drive.
- `toepwar-backup run`: an extra backup right now.
- `journalctl -u toepwar-backup -n 50`: why one failed.
- `systemctl list-timers toepwar-backup`: when the next one runs.

If the script changes in git later, install it again with step 2. A deploy never does that by itself; its log on GitHub says "differs from ... in git" when it's time.

The server holds the access to the Drive folder, so someone who breaks into the server could delete the backups there. Every few months, download one from Drive to your laptop as well. It is encrypted, so it's safe to keep there.

**If the alert comes,** run `journalctl -u toepwar-backup -n 50` and read the last lines:

- "Google Drive doesn't answer", `invalid_grant` or `401`: Google ended the access. Sign in with the `ssh -L ...` line from step 2, run `toepwar-backup setup`, and give the **same** Client ID and secret as before. (With a new pair, the old backups become invisible to the script.)
- "less than half as big" or "no people in it": **look at the app before anything else.** If data is missing, don't run anything; the good backups are still on Drive. Only if you deleted a lot on purpose, run `toepwar-backup run smaller`.
- "Too little free disk space": the server's disk is nearly full.

**If the private key was lost or never worked,** the existing backups can't be opened by anyone. Make a new key right away: `rm /etc/toepwar/backup-recipients.txt`, then `toepwar-backup setup`, then step 4. Never throw an old key away while you still want a backup made with it.

## If the server is lost

This takes a few hours. You need what is in your password manager (the table at the top), and `docs/hosting-zcom-move.md` ("the hosting guide") and `docs/auto-deploy.md`. Do the steps in this order; don't follow the other two guides from start to end.

**First, the address.** A new server has a new IP address.

- **With your own domain** (strongly recommended before launch): change its A records to the new IP (hosting guide, step 2). The apps on people's phones then find the new server by themselves.
- **Without it,** today's addresses (`118-27-149-56.sslip.io`) contain the old server's IP and stop working for good. The new IP must then replace the old one everywhere: in the code (`landing/index.html`, `landing/main.js`, `deploy/frontends.ps1`), in your saved `backend.env` (`PUBLIC_BASE_URL`, `CORS_ALLOWED_ORIGINS`) and Caddyfile, and on GitHub (step 6 below). Everyone also needs a new phone app. Ask Claude for the code part.

1. **The new server.** Hosting guide, **steps 1 and 3**. Write down the new database password it prints. On your laptop, put the new IP into `~/.ssh/config`.
2. **The code and the settings.** Hosting guide, **step 4**, but instead of copying from Render, paste your saved `backend.env` and `firebase.json`. In `DATABASE_URL`, replace the old password with the new one from step 1. Run the lines that lock both files down.
3. **The backup.** On Google Drive, open the folder `toepwar-backups` and download the newest `nightly-....dump.age`. If the data was already damaged before the server was lost, take the last one from before that. Copy it to the server from the folder it was downloaded to:

   ```powershell
   scp nightly-20270131-193000.dump.age toepwar:backup.dump.age
   ```

   Use your file's name in place of `nightly-20270131-193000.dump.age`. Then on the server, as root:

   ```bash
   apt-get install -y age
   cd /home/ubuntu
   sudo -u postgres dropdb --if-exists --force toepwar && sudo -u postgres createdb -O toepwar toepwar
   ```

   This line by itself; then paste the key and press Enter:

   ```bash
   read -rsp "Private key: " key; echo
   ```

   ```bash
   set -o pipefail
   age -d -i <(printf '%s\n' "$key") backup.dump.age | (cd / && sudo -u postgres pg_restore --exit-on-error -d toepwar) && echo "RESTORED"
   unset key
   (cd / && sudo -u postgres psql -d toepwar -c "SELECT (SELECT count(*) FROM users) AS people, (SELECT count(*) FROM transactions) AS entries")
   ```

   It must print `RESTORED` and numbers that look right. **Never run these lines on a server that still works:** they replace its whole database.
4. **Skip the hosting guide's step 5.** It would load the old Render data over what you just restored.
5. **The services.** Hosting guide, **step 6**: create the service file, but paste your **saved Caddyfile** instead of the one printed there. Don't create `/opt/toepwar/deploy.sh`; it was replaced. From "Start everything", run only `systemctl daemon-reload && systemctl enable toepwar`.
6. **The deploy.** `docs/auto-deploy.md`, **steps 2 to 6**, with the new IP wherever `118.27.149.56` stands. On GitHub, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` and `DEPLOY_HOST` get new values, and `API_BASE_URL` too if the address changed. The run in its step 6 starts the server and uploads the web app and the admin panel. Then run `systemctl reload caddy`.
7. **Check.** Open the web app and sign in: your entries must be there. Then go through the hosting guide's step 9.
8. **Backups again.** Steps 2 to 4 of this page, with the same Google Client ID and secret. It makes a **new** private key. Save it next to the old one, not over it: the older backups still need the old key.

What was added after the last good backup is lost: normally at most one day.
