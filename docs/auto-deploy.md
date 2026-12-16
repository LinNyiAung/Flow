# Auto-deploy: one-time setup

After this setup, every push to `main` goes live by itself. GitHub's **Deploy** workflow (`.github/workflows/deploy.yml`) does this:

1. It builds the admin panel and the web app. GitHub's key isn't on the machine yet at this point.
2. It deploys the **server**: the latest code, a **backup of the database**, the database update, the restart, the landing page and a health check. If the backup fails, nothing changes.
3. It uploads the **admin panel**, then the **web app**.

A step runs only if the one before it worked. GitHub emails you when a deploy fails. Each deploy has a log on GitHub's Actions tab, and there is a **Run workflow** button to deploy again by hand.

GitHub logs in with a key of its own, and that key can do only three things on the server: deploy, upload the admin panel and upload the web app (`deploy/server/ci-entry.sh`). Anything else is refused. The two server scripts are installed by hand into a folder only root can change. Neither a push nor the app itself can change what they do.

## Step 1. Push this change

Push `main` with this change on it. The first Deploy run on GitHub fails with "Auto-deploy is not set up yet". That's expected, and it changes nothing.

## Step 2. Make GitHub's key (on the laptop)

```powershell
ssh-keygen -t ed25519 -C github-deploy -f $HOME\.ssh\toepwar_github_deploy
```

When it asks for a passphrase, press Enter twice. GitHub can't type a passphrase, so the key has none. That's why it is locked down in Step 3.

Then copy the public half to the server:

```powershell
scp $HOME\.ssh\toepwar_github_deploy.pub toepwar:/tmp/github_deploy.pub
```

## Step 3. Set up the server

Run `ssh toepwar`, then `sudo -i`, then paste:

```bash
cd /opt/toepwar/app
sudo -u toepwar git fetch --quiet origin main
sudo -u toepwar git log -1 --oneline origin/main   # must match the newest commit on GitHub's main

# The deploy script and the GitHub key's only command, installed where only root can change them
tmp=$(mktemp)
sudo -u toepwar git show origin/main:deploy/server/deploy.sh   > "$tmp" && install -o root -g root -m 755 "$tmp" /usr/local/sbin/toepwar-deploy
sudo -u toepwar git show origin/main:deploy/server/ci-entry.sh > "$tmp" && install -o root -g root -m 755 "$tmp" /usr/local/sbin/toepwar-ci-entry
rm -f "$tmp"

# The old deploy script sits in a folder the app's user can write to, so retire it
rm -f /opt/toepwar/deploy.sh

# Let the GitHub key in, locked to that one command (the sed makes sure it starts on a new line)
sed -i -e '$a\' /home/ubuntu/.ssh/authorized_keys
printf 'command="/usr/local/sbin/toepwar-ci-entry",restrict %s\n' "$(cat /tmp/github_deploy.pub)" >> /home/ubuntu/.ssh/authorized_keys
rm /tmp/github_deploy.pub

# Check: should print "ok"
sudo -u ubuntu sudo -n true && echo ok

# The line GitHub needs to recognise this server (copy it for Step 5)
awk '{print "118.27.149.56", $1, $2}' /etc/ssh/ssh_host_ed25519_key.pub
```

Nothing is deployed yet, and the app keeps running as it is.

**When git has a newer version of these two scripts**, the deploy log on GitHub shows a yellow warning saying the installed script "differs ... in git". Only update them for a change you made yourself in git:

1. Run the `git fetch` and `git log` lines above. Check that the commit matches the newest one on GitHub.
2. Look at what would change:

   ```bash
   sudo -u toepwar git show origin/main:deploy/server/deploy.sh | diff /usr/local/sbin/toepwar-deploy -
   ```

3. Run the `tmp=…`, `git show … install` and `rm` lines above.

If the warning appears without you having changed those files in git, don't reinstall. Something else has changed the server's copy of the code.

## Step 4. Check the key is locked (on the laptop)

```powershell
ssh -i $HOME\.ssh\toepwar_github_deploy -o IdentitiesOnly=yes ubuntu@118.27.149.56 hello
```

It should answer "Refused: this key can only deploy the server or upload the admin panel or web app."

## Step 5. Add the settings on GitHub

On GitHub, open the repository and go to **Settings → Environments**. Open `production`. The Step 1 run already created it, with no rules yet. If it isn't there, click **New environment** and name it `production`.

1. Under **Deployment branches and tags**, choose **Selected branches and tags** and add the rule `main`. **Don't skip this.** It is what stops any other branch from using the key.
2. Leave **Required reviewers** off, so deploys don't wait for a click.
3. Under **Environment secrets**, add two secrets:

   | Name | Value |
   |---|---|
   | `DEPLOY_SSH_KEY` | The whole private key file. Open it with `notepad $HOME\.ssh\toepwar_github_deploy` and copy everything, including the `-----BEGIN` and `-----END` lines. |
   | `DEPLOY_KNOWN_HOSTS` | The line the server printed at the end of Step 3. It starts with `118.27.149.56 ssh-ed25519`. |

4. Under **Environment variables**, add two variables:

   | Name | Value |
   |---|---|
   | `DEPLOY_HOST` | `118.27.149.56` |
   | `API_BASE_URL` | `https://api.118-27-149-56.sslip.io` |

GitHub now holds the private key. You can delete the two `toepwar_github_deploy` files from `$HOME\.ssh`, or keep them for the Step 4 check.

## Step 6. First deploy

Open **Actions → Deploy → Run workflow** and pick branch `main`. Then watch the run.

- The first run builds both sites, which takes about 10 minutes.
- Next comes the server step. It shows the backup file name and ends with "Backend is up."
- Finally both uploads run.

The first deploy puts every change on `main` live at once, including all the database updates since the last deploy.

## Day to day

- **Push to `main`, and it's live** about 10 to 15 minutes later.
- **Pushing twice close together** is fine. The later run waits. If a run finds that a newer commit is already on `main`, it stops without deploying anything, because the newer run deploys everything.
- **Only `main` deploys.** Branches never do.
- **Deploying by hand still works.** The server: `ssh toepwar sudo /usr/local/sbin/toepwar-deploy`. The sites: `deploy/frontends.ps1`.
- **Run the tests before you push.** GitHub doesn't run them, because they need the local test database.

## When the domain is bought

1. In the `production` environment, change `API_BASE_URL` to `https://api.toepwar.com`.
2. If `DEPLOY_HOST` becomes a name instead of the IP, set it.
3. Also replace `DEPLOY_KNOWN_HOSTS` with the Step 3 `awk` line, using that name in place of `118.27.149.56`.

## Backups and going back

Each deploy saves `/var/backups/toepwar/pre-deploy-<time>-<commit>.dump`, and the newest 10 are kept. They live on the server only, so they don't replace the off-server backups planned in `docs/hosting-zcom-move.md`.

If a deploy breaks the data, do this on the server as root. It replaces the whole database with the backup:

```bash
ls -lt /var/backups/toepwar          # pick the backup from just before the bad deploy
systemctl stop toepwar
sudo -u postgres dropdb --force toepwar
sudo -u postgres createdb -O toepwar toepwar
sudo -u postgres pg_restore --exit-on-error -d toepwar < /var/backups/toepwar/<file>.dump
```

Then, on the laptop, revert the bad commit on `main` and push. The next deploy puts the matching code back and starts the app.
