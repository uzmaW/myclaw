#!/bin/bash
# Production deployment script for CLAW multi-tenant SaaS
# Target: Ubuntu 22.04 LTS on VPS (DigitalOcean, Hetzner, etc.)

set -e

echo "🚀 CLAW Production Deployment"
echo "================================"

# Configuration
APP_DIR="/opt/claw"
APP_USER="claw"
DOMAIN="${DOMAIN:-claw.yourdomain.com}"
PYTHON_VERSION="3.11"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

info() { echo -e "${GREEN}[INFO]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

# Check if running as root
if [ "$EUID" -ne 0 ]; then
  error "Please run as root (use sudo)"
fi

info "Step 1: System Update"
apt update && apt upgrade -y

info "Step 2: Install Dependencies"
apt install -y \
  python${PYTHON_VERSION} \
  python${PYTHON_VERSION}-venv \
  python3-pip \
  nginx \
  certbot \
  python3-certbot-nginx \
  git \
  postgresql-client \
  redis-server

info "Step 3: Create App User"
if ! id -u $APP_USER > /dev/null 2>&1; then
  useradd -r -s /bin/bash -d $APP_DIR $APP_USER
  info "Created user: $APP_USER"
else
  info "User $APP_USER already exists"
fi

info "Step 4: Clone Repository"
if [ ! -d "$APP_DIR" ]; then
  git clone https://github.com/yourusername/claw.git $APP_DIR
  chown -R $APP_USER:$APP_USER $APP_DIR
else
  info "Repository already cloned, pulling latest"
  cd $APP_DIR
  sudo -u $APP_USER git pull
fi

info "Step 5: Create Virtual Environment"
cd $APP_DIR
if [ ! -d "venv" ]; then
  sudo -u $APP_USER python${PYTHON_VERSION} -m venv venv
  info "Virtual environment created"
fi

info "Step 6: Install Python Dependencies"
sudo -u $APP_USER venv/bin/pip install --upgrade pip
sudo -u $APP_USER venv/bin/pip install -r requirements.txt

info "Step 7: Create Environment File"
if [ ! -f "$APP_DIR/.env.production" ]; then
  cat > $APP_DIR/.env.production <<EOF
# Database (Neon PostgreSQL)
DB_URL=postgresql://user:password@host/claw?sslmode=require

# JWT Secret
CLAW_SECRET_KEY=$(openssl rand -hex 32)

# Stripe
STRIPE_SECRET_KEY=sk_live_...
STRIPE_WEBHOOK_SECRET=whsec_...
STRIPE_PRICE_PRO=price_...
STRIPE_PRICE_ENTERPRISE=price_...

# OpenAI (for Pro/Enterprise tiers)
OPENAI_API_KEY=sk-...

# Storage (S3 or R2)
CLAW_STORAGE=s3
CLAW_S3_BUCKET=claw-production
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...

# Redis
REDIS_URL=redis://localhost:6379/0

# App Settings
CLAW_MAX_STEPS=8
CLAW_LLM_TIMEOUT=300
EOF
  chown $APP_USER:$APP_USER $APP_DIR/.env.production
  chmod 600 $APP_DIR/.env.production
  warn "Please edit $APP_DIR/.env.production with your actual values"
else
  info ".env.production file already exists"
fi

info "Step 8: Configure Systemd Service"
cat > /etc/systemd/system/claw.service <<EOF
[Unit]
Description=CLAW AI Agent Multi-Tenant SaaS
After=network.target redis.service

[Service]
Type=simple
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
Environment="PATH=$APP_DIR/venv/bin"
EnvironmentFile=$APP_DIR/.env.production
ExecStart=$APP_DIR/venv/bin/uvicorn claw.web.app:app \\
  --host 0.0.0.0 \\
  --port 8000 \\
  --workers 4 \\
  --log-level info
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

info "Step 9: Configure Nginx"
cat > /etc/nginx/sites-available/claw <<EOF
upstream claw_backend {
    server 127.0.0.1:8000;
}

server {
    listen 80;
    server_name $DOMAIN;
    
    client_max_body_size 50M;
    
    location / {
        proxy_pass http://claw_backend;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        
        # WebSocket support
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        
        # Timeouts
        proxy_connect_timeout 300s;
        proxy_send_timeout 300s;
        proxy_read_timeout 300s;
    }
    
    location /static {
        alias $APP_DIR/claw/web/static;
        expires 7d;
        add_header Cache-Control "public, immutable";
    }
}
EOF

ln -sf /etc/nginx/sites-available/claw /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t || error "Nginx configuration error"

info "Step 10: Start Services"
systemctl daemon-reload
systemctl enable claw
systemctl start claw
systemctl enable nginx
systemctl restart nginx
systemctl enable redis-server
systemctl start redis-server

info "Step 11: Configure SSL"
if [ ! -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
  certbot --nginx -d $DOMAIN --non-interactive --agree-tos --email admin@$DOMAIN
else
  info "SSL certificate already exists"
fi

info "Step 12: Configure Firewall"
if command -v ufw &> /dev/null; then
  ufw allow 22/tcp
  ufw allow 80/tcp
  ufw allow 443/tcp
  ufw --force enable
fi

echo ""
echo "================================"
echo -e "${GREEN}✅ Deployment Complete!${NC}"
echo "================================"
echo ""
echo "Next Steps:"
echo "1. Edit $APP_DIR/.env.production with your credentials"
echo "2. Restart: systemctl restart claw"
echo "3. Check logs: journalctl -u claw -f"
echo "4. Visit: https://$DOMAIN"
echo ""
