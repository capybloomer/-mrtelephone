#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
#  Mr.Telephone — VPS Deploy Script
#  Run this on your Ubuntu 22.04 VPS after uploading your files.
#
#  Usage:
#    chmod +x deploy.sh
#    ./deploy.sh
# ─────────────────────────────────────────────────────────────────────────────

set -e  # Exit immediately on any error

# ── Colors ────────────────────────────────────────────────────────────────────
PINK='\033[0;35m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BOLD='\033[1m'
NC='\033[0m' # No Color

log()     { echo -e "${PINK}▶${NC}  $1"; }
success() { echo -e "${GREEN}✔${NC}  $1"; }
warn()    { echo -e "${YELLOW}⚠${NC}  $1"; }
error()   { echo -e "${RED}✖${NC}  $1"; exit 1; }
header()  { echo -e "\n${BOLD}${PINK}$1${NC}\n"; }

# ── Must run as root ──────────────────────────────────────────────────────────
if [ "$EUID" -ne 0 ]; then
  error "Please run as root (try: sudo ./deploy.sh)"
fi

# ─────────────────────────────────────────────────────────────────────────────
header "  📞  Mr.Telephone — Deployment Setup"
# ─────────────────────────────────────────────────────────────────────────────

# ── Collect config ────────────────────────────────────────────────────────────
echo -e "${BOLD}Enter your domain name${NC} (e.g. mrtelephone.fun — no www, no https://):"
read -r DOMAIN
DOMAIN="${DOMAIN#www.}"   # strip www. if accidentally included
DOMAIN="${DOMAIN#https://}"
DOMAIN="${DOMAIN#http://}"
DOMAIN="${DOMAIN%/}"

if [ -z "$DOMAIN" ]; then
  error "Domain cannot be empty."
fi

echo ""
echo -e "${BOLD}Enter the email address for SSL certificate notices${NC} (Let's Encrypt):"
read -r SSL_EMAIL

if [ -z "$SSL_EMAIL" ]; then
  error "Email cannot be empty (required by Let's Encrypt)."
fi

APP_DIR="/opt/mrtelephone"
SERVICE_NAME="mrtelephone"
APP_PORT=3000

echo ""
echo -e "  Domain    : ${PINK}${DOMAIN}${NC}"
echo -e "  App dir   : ${PINK}${APP_DIR}${NC}"
echo -e "  SSL email : ${PINK}${SSL_EMAIL}${NC}"
echo ""
read -r -p "  Looks good? Press Enter to continue or Ctrl+C to cancel..."

# ─────────────────────────────────────────────────────────────────────────────
header "  [1/6]  Updating system & installing dependencies"
# ─────────────────────────────────────────────────────────────────────────────

log "Updating apt package list..."
apt-get update -qq

log "Installing nginx, certbot, and python3..."
apt-get install -y -qq nginx certbot python3-certbot-nginx python3 ufw

success "Dependencies installed."

# ─────────────────────────────────────────────────────────────────────────────
header "  [2/6]  Copying app files"
# ─────────────────────────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ "$SCRIPT_DIR" != "$APP_DIR" ]; then
  log "Copying files to ${APP_DIR}..."
  mkdir -p "$APP_DIR"
  cp -r "$SCRIPT_DIR"/. "$APP_DIR/"
  success "Files copied to ${APP_DIR}."
else
  success "Files already in ${APP_DIR}."
fi

# Fix permissions
chown -R root:root "$APP_DIR"
chmod -R 755 "$APP_DIR"
chmod 600 "$APP_DIR/data.db" 2>/dev/null || true

# ─────────────────────────────────────────────────────────────────────────────
header "  [3/6]  Configuring firewall"
# ─────────────────────────────────────────────────────────────────────────────

log "Allowing SSH, HTTP, and HTTPS through firewall..."
ufw allow OpenSSH   > /dev/null
ufw allow 'Nginx Full' > /dev/null
ufw --force enable  > /dev/null
success "Firewall configured."

# ─────────────────────────────────────────────────────────────────────────────
header "  [4/6]  Configuring Nginx reverse proxy"
# ─────────────────────────────────────────────────────────────────────────────

NGINX_CONF="/etc/nginx/sites-available/${SERVICE_NAME}"

log "Writing nginx config..."
cat > "$NGINX_CONF" << EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} www.${DOMAIN};

    # Security headers
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;

    # Proxy to Python app
    location / {
        proxy_pass         http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
        proxy_read_timeout 60s;
    }

    # Hide server info
    server_tokens off;
}
EOF

# Enable the site
ln -sf "$NGINX_CONF" /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default   # remove default page

log "Testing nginx config..."
nginx -t

log "Reloading nginx..."
systemctl reload nginx

success "Nginx configured for ${DOMAIN}."

# ─────────────────────────────────────────────────────────────────────────────
header "  [5/6]  Setting up systemd service"
# ─────────────────────────────────────────────────────────────────────────────

log "Creating systemd service..."
cat > "/etc/systemd/system/${SERVICE_NAME}.service" << EOF
[Unit]
Description=Mr.Telephone Phone Review Site
Documentation=https://${DOMAIN}
After=network.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/python3 ${APP_DIR}/server.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal
SyslogIdentifier=${SERVICE_NAME}

# Basic hardening
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
EOF

log "Enabling and starting service..."
systemctl daemon-reload
systemctl enable "${SERVICE_NAME}" > /dev/null
systemctl restart "${SERVICE_NAME}"

# Give it a moment to start
sleep 2

if systemctl is-active --quiet "${SERVICE_NAME}"; then
  success "Service is running."
else
  error "Service failed to start. Check logs with: journalctl -u ${SERVICE_NAME} -n 50"
fi

# ─────────────────────────────────────────────────────────────────────────────
header "  [6/6]  Obtaining SSL certificate (HTTPS)"
# ─────────────────────────────────────────────────────────────────────────────

warn "This step requires your DNS to already be pointing at this server."
warn "If you haven't updated your Namecheap DNS yet, you can run this later:"
warn "  certbot --nginx -d ${DOMAIN} -d www.${DOMAIN}"
echo ""
read -r -p "  DNS is set up and ready — run certbot now? [y/N] " CERTBOT_NOW

if [[ "$CERTBOT_NOW" =~ ^[Yy]$ ]]; then
  log "Running certbot..."
  certbot --nginx \
    --non-interactive \
    --agree-tos \
    --email "$SSL_EMAIL" \
    --redirect \
    -d "$DOMAIN" \
    -d "www.${DOMAIN}"

  # Auto-renew (certbot installs a timer, just confirm it)
  systemctl enable certbot.timer 2>/dev/null || true

  success "SSL certificate installed! Auto-renewal is active."
else
  warn "Skipping SSL for now. Run this when DNS is ready:"
  echo ""
  echo "    certbot --nginx -d ${DOMAIN} -d www.${DOMAIN}"
  echo ""
fi

# ─────────────────────────────────────────────────────────────────────────────
header "  ✅  Deployment complete!"
# ─────────────────────────────────────────────────────────────────────────────

echo -e "  Site URL     : ${PINK}https://${DOMAIN}${NC}"
echo -e "  App files    : ${BOLD}${APP_DIR}${NC}"
echo -e "  Database     : ${BOLD}${APP_DIR}/data.db${NC}"
echo ""
echo -e "  ${BOLD}Useful commands:${NC}"
echo -e "    View live logs   →  ${PINK}journalctl -u ${SERVICE_NAME} -f${NC}"
echo -e "    Restart app      →  ${PINK}systemctl restart ${SERVICE_NAME}${NC}"
echo -e "    Stop app         →  ${PINK}systemctl stop ${SERVICE_NAME}${NC}"
echo -e "    Renew SSL cert   →  ${PINK}certbot renew${NC}"
echo ""

# Show bootstrap invite if DB is brand new
BOOTSTRAP=$(python3 - << PYEOF
import sqlite3, os
db = os.path.join("${APP_DIR}", "data.db")
if not os.path.exists(db):
    print("(database not yet created — start the server first)")
else:
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT code FROM invites WHERE created_by IS NULL AND used_by IS NULL").fetchone()
    if row:
        print(row[0])
    conn.close()
PYEOF
)

if [ -n "$BOOTSTRAP" ] && [ "$BOOTSTRAP" != "(database not yet created — start the server first)" ]; then
  echo -e "  ${BOLD}${PINK}First-run invite link:${NC}"
  echo -e "    https://${DOMAIN}/register?code=${BOOTSTRAP}"
  echo ""
fi

echo -e "${PINK}  Mr.Telephone is live. 📞${NC}"
echo ""
