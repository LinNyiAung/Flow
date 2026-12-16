# Auto-deploy: one-time setup

After this setup, every push to `main` goes live by itself. GitHub (the **Deploy** workflow, `.github/workflows/deploy.yml`) does, in order:

1. **Server.** Backup of the database, then the database update, the restart, the landing page and a health check. If the backup fails, nothing changes.
2. **Admin panel.** Builds it and uploads it.
3. **Web app.** Builds it and uploads it.

A step runs only if the one before it worked. GitHub emails you when a deploy fails. The Actions tab on GitHub has a log of every deploy and a **Run workflow** button to deploy again by hand.

GitHub logs in with a key of its own, and that key can do only three things on the server: deploy, upload the admin panel, upload the web app (`deploy/server/ci-entry.sh`). Anything else it tries is refused.

## Step 1. Push this change

Push `main` with this change on it. The first Deploy run on GitHub fails with "Auto-deploy is not set up yet". That is expected, and it changes nothing.

## Step 2. Make GitHub's key (on the laptop)

```powershell
ssh-keygen -t ed25519 -C github-deploy -f $HOME\.ssh\toepwar_github_deploy
```

When it asks for a passphrase, press Enter twice. GitHub can't type a passphrase, so this key has none; that is why it is locked down in Step 3.

Then copy the public half to the server:

```powershell
scp $HOME\.ssh\toepwar_github_deploy.pub toepwar:/tmp/github_deploy.pub
```

## Step 3. Set up the server

`ssh toepwar`, then `sudo -i`, then paste:

```bash
cd /opt/toepwar/app
sudo -u toepwar git fetch --quiet origin main

# The deploy starter and the GitHub key's only command, taken from the code just fetched
sudo -u toepwar git show origin/main:deploy/server/deploy.sh   > /opt/toepwar/deploy.sh
sudo -u toepwar git show origin/main:deploy/server/ci-entry.sh > /opt/toepwar/ci-entry.sh
chown root:root /opt/toepwar/deploy.sh /opt/toepwar/ci-entry.sh
chmod 700 /opt/toepwar/deploy.sh
chmod 755 /opt/toepwar/ci-entry.sh

# Let the GitHub key in, locked to that one command
printf 'command="/opt/toepwar/ci-entry.sh",restrict %s\n' "$(cat /tmp/github_deploy.pub)" >> /home/ubuntu/.ssh/authorized_keys
rm /tmp/github_deploy.pub

# Checks: both should print "ok"
sudo -u ubuntu test -x /opt/toepwar/ci-entry.sh && echo ok
sudo -u ubuntu sudo -n true && echo ok

# The line GitHub needs to recognise this server (copy it for Step 5)
awk '{print "118.27.149.56", $1, $2}' /etc/ssh/ssh_host_ed25519_key.pub
```

This doesn't deploy anything yet. The app keeps running as it is.

## Step 4. Check the key is locked (on the laptop)

```powershell
ssh -i $HOME\.ssh\toepwar_github_deploy -o IdentitiesOnly=yes ubuntu@118.27.149.56 hello
```

It should answer "Refused: this key can only deploy the server or upload the admin panel or web app." That shows the key can't be used for anything else.

## Step 5. Add the settings on GitHub

On GitHub, open the repository, then **Settings → Secrets and variables → Actions**.

On the **Secrets** tab, add two secrets:

| Name | Value |
|---|---|
| `DEPLOY_SSH_KEY` | The whole private key file. Open it with `notepad $HOME\.ssh\toepwar_github_deploy` and copy everything, including the `-----BEGIN` and `-----END` lines. |
| `DEPLOY_KNOWN_HOSTS` | The line the server printed at the end of Step 3. It starts with `118.27.149.56 ssh-ed25519`. |

On the **Variables** tab, add two variables:

| Name | Value |
|---|---|
| `DEPLOY_HOST` | `118.27.149.56` |
| `API_BASE_URL` | `https://api.118-27-149-56.sslip.io` (change it to `https://api.toepwar.com` once the domain is bought) |

GitHub now holds the private key. You can delete the two `toepwar_github_deploy` files from `$HOME\.ssh`, or keep them for Step 4 checks later. They give no access beyond what Step 4 shows.

## Step 6. First deploy

On GitHub, open **Actions → Deploy → Run workflow** (branch `main`). Watch it go green. The server step prints the backup file name, and then "Backend is up."

## Day to day

- **Push to `main`, and it's live** a few minutes later: the server first, the web app last, about 10 minutes in all.
- **Two pushes close together:** the second deploy waits for the first to finish.
- **Branches don't deploy.** Only `main` does.
- **Uploading by hand still works:** `deploy/frontends.ps1` and `ssh toepwar sudo /opt/toepwar/deploy.sh`.
- **Run the tests before you push.** GitHub doesn't run them, because they need the local test database.

## Backups and going back

Each deploy saves `/var/backups/toepwar/pre-deploy-<time>-<commit>.dump`, and the newest 10 are kept. They live on the server only, so they don't replace the off-server backups planned in `docs/hosting-zcom-move.md`.

If a deploy breaks the data, do this on the server as root:

```bash
ls -lt /var/backups/toepwar                      # pick the backup from just before the bad deploy
systemctl stop toepwar
sudo -u postgres pg_restore --clean --if-exists -d toepwar /var/backups/toepwar/<file>.dump
```

Then, on the laptop, revert the bad commit on `main` and push. The next deploy puts the matching code back and starts the app.
