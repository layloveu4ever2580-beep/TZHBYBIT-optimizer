#!/usr/bin/env bash
# Run as root on a fresh Ubuntu droplet, from inside the cloned repo:
#   bash deploy/setup.sh YOUR_DROPLET_IP
set -euo pipefail

IP="${1:?usage: bash deploy/setup.sh YOUR_DROPLET_IP}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
APP=/home/optimizer/optimizer-deploy

apt-get update
apt-get install -y python3 nginx ufw

id optimizer >/dev/null 2>&1 || adduser --disabled-password --gecos "" optimizer
if [ "$SRC" != "$APP" ]; then
  mkdir -p "$APP"
  cp -a "$SRC"/. "$APP"/
fi
chown -R optimizer:optimizer "$APP"

# Watchlist is needed by the full-run button
sudo -u optimizer bash -c "cd $APP/sweep-runner && python3 -m src.coins" || echo "Watchlist build failed (Bybit blocked?). Retry later."

sed "s/YOUR_DROPLET_IP/$IP/" "$APP/deploy/optimizer.service" > /etc/systemd/system/optimizer.service
cp "$APP/deploy/nginx-optimizer.conf" /etc/nginx/sites-available/optimizer
ln -sf /etc/nginx/sites-available/optimizer /etc/nginx/sites-enabled/optimizer
rm -f /etc/nginx/sites-enabled/default

systemctl daemon-reload
systemctl enable --now optimizer
nginx -t && systemctl reload nginx

ufw allow OpenSSH
ufw allow 80/tcp
ufw --force enable

echo "Done. Open http://$IP"
