#!/usr/bin/env bash
# Instala o Minha Viagem Ideal numa VPS Ubuntu (Oracle Cloud).
# Uso: sudo bash install.sh [pasta-do-codigo]
set -euo pipefail

SRC="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
APP_DIR=/opt/minha-viagem-ideal
SERVICE_USER=viagem
ENV_FILE=/etc/minha-viagem-ideal.env
PORT="${PORT:-8765}"

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 nginx rsync >/dev/null

id -u "$SERVICE_USER" >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"

mkdir -p "$APP_DIR"
rsync -a --delete --exclude data --exclude .git --exclude __pycache__ "$SRC"/ "$APP_DIR"/
mkdir -p "$APP_DIR/data"
chown -R "$SERVICE_USER":"$SERVICE_USER" "$APP_DIR"

if [ ! -f "$ENV_FILE" ]; then
  PASS=$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-16)
  cat > "$ENV_FILE" <<ENVEOF
HOST=0.0.0.0
PORT=$PORT
APP_PASSWORD=$PASS
ENVEOF
  chmod 600 "$ENV_FILE"
fi

install -m644 "$APP_DIR/deploy/minha-viagem-ideal.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now minha-viagem-ideal
systemctl restart minha-viagem-ideal

install -m644 "$APP_DIR/deploy/nginx.conf" /etc/nginx/sites-available/minha-viagem-ideal
ln -sf /etc/nginx/sites-available/minha-viagem-ideal /etc/nginx/sites-enabled/minha-viagem-ideal
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

# imagens da Oracle vêm com iptables bloqueando tudo além da 22
iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null || iptables -I INPUT 6 -p tcp --dport 80 -j ACCEPT
iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || iptables -I INPUT 6 -p tcp --dport 443 -j ACCEPT
netfilter-persistent save >/dev/null 2>&1 || true

# Chrome headless (opcional) para exportar o guia em PDF
if ! command -v google-chrome >/dev/null 2>&1; then
  case "$(uname -m)" in
    aarch64|arm64) CHROME_URL=https://dl.google.com/linux/direct/google-chrome-stable_current_arm64.deb ;;
    *) CHROME_URL=https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb ;;
  esac
  if curl -fsSL -o /tmp/chrome.deb "$CHROME_URL"; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq /tmp/chrome.deb >/dev/null 2>&1 || true
  fi
  rm -f /tmp/chrome.deb
fi

echo
echo "  Minha Viagem Ideal instalado em $APP_DIR"
echo "  senha de acesso: $(grep APP_PASSWORD "$ENV_FILE" | cut -d= -f2)"
echo "  status: $(systemctl is-active minha-viagem-ideal)"
echo
