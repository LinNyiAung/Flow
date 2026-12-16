#!/usr/bin/env bash
# Installed once by hand as /opt/toepwar/deploy.sh (root, mode 700); see docs/auto-deploy.md.
# It only brings the code up to date; the steps themselves live in git (deploy-steps.sh), so changing
# them needs no visit to the server.
set -euo pipefail
cd /opt/toepwar/app
sudo -u toepwar git fetch --quiet origin main
sudo -u toepwar git reset --hard --quiet origin/main
exec bash /opt/toepwar/app/deploy/server/deploy-steps.sh
