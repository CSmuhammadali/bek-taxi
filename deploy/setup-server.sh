#!/usr/bin/env bash
# One-time preparation of a fresh Ubuntu 24.04 server (run as root or with sudo).
# Installs Docker, a firewall (SSH/HTTP/HTTPS only), automatic security updates,
# swap, and the daily backup cron job.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/bektaxi}"
export DEBIAN_FRONTEND=noninteractive

apt-get update -y
apt-get upgrade -y
apt-get install -y ca-certificates curl ufw unattended-upgrades fail2ban rsync

# Docker Engine + compose plugin from Docker's official repository.
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker

# Firewall: only SSH, HTTP (certificate issuance / redirect) and HTTPS.
if iptables -S INPUT 2>/dev/null | grep -q -- '-j REJECT'; then
  # Oracle Cloud images ship their own iptables rules (ending in REJECT); open
  # 80/443 in front of it instead of layering ufw on top.
  for port in 80 443; do
    iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null \
      || iptables -I INPUT 5 -p tcp -m state --state NEW --dport "$port" -j ACCEPT
  done
  apt-get install -y iptables-persistent
  netfilter-persistent save
else
  ufw allow OpenSSH
  ufw allow 80/tcp
  ufw allow 443/tcp
  ufw --force enable
fi

# SSH: keys only.
if grep -qE '^#?PasswordAuthentication' /etc/ssh/sshd_config; then
  sed -i -E 's/^#?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
else
  echo 'PasswordAuthentication no' >> /etc/ssh/sshd_config
fi
systemctl reload ssh || systemctl reload sshd || true

dpkg-reconfigure -f noninteractive unattended-upgrades

# 2 GB swap so image builds do not run out of memory on a 2 GB machine.
if [ "$(free -m | awk '/Mem:/{print $2}')" -lt 3500 ] && ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

mkdir -p "$APP_DIR"
cat > /etc/cron.d/bektaxi-backup <<EOF
30 3 * * * root APP_DIR=$APP_DIR bash $APP_DIR/deploy/backup.sh >> /var/log/bektaxi-backup.log 2>&1
EOF
chmod 644 /etc/cron.d/bektaxi-backup

echo "server ready"
