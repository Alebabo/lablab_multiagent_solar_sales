# Vultr Deployment

This project deploys as three Docker services:

- `caddy`: public reverse proxy on ports `80` and `443`
- `frontend`: built Vite/React static app, internal only
- `backend`: FastAPI service, internal only

Only Caddy is exposed to the internet. API, webhook, and websocket paths are
proxied to FastAPI; all other paths serve the frontend.

## 1. Create the Server

Create an Ubuntu 24.04 LTS Vultr instance. The smallest practical demo size is
2 GB RAM; use 4 GB RAM if real API traffic, builds, or voice workflows run on
the same box.

Point your DNS record to the server IP before enabling HTTPS:

```text
A app.example.com -> YOUR_VULTR_IP
```

## 2. Install Docker

SSH into the server:

```bash
ssh root@YOUR_VULTR_IP
```

Install Docker Engine and the Compose plugin:

```bash
apt-get update
apt-get install -y ca-certificates curl gnupg
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Open only SSH, HTTP, and HTTPS:

```bash
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
```

Vultr also has a cloud firewall. If you use it, allow inbound TCP `22`, `80`,
and `443`.

## 3. Upload the Project

From your local Windows PowerShell:

```powershell
tar.exe --exclude=.git --exclude=.env --exclude=backend/.env --exclude=backend/.venv --exclude=backend/runtime --exclude=backend/app/runtime --exclude=frontend/node_modules --exclude=frontend/dist --exclude=*.tsbuildinfo -czf pingusolarai-deploy.tar.gz .
scp pingusolarai-deploy.tar.gz root@YOUR_VULTR_IP:/opt/
```

From macOS, Linux, WSL, or Git Bash:

```bash
tar \
  --exclude=.git \
  --exclude=.env \
  --exclude=backend/.env \
  --exclude=backend/.venv \
  --exclude=backend/runtime \
  --exclude=backend/app/runtime \
  --exclude=frontend/node_modules \
  --exclude=frontend/dist \
  --exclude=*.tsbuildinfo \
  -czf pingusolarai-deploy.tar.gz .
scp pingusolarai-deploy.tar.gz root@YOUR_VULTR_IP:/opt/
```

On the server:

```bash
mkdir -p /opt/pingusolarai
tar -xzf /opt/pingusolarai-deploy.tar.gz -C /opt/pingusolarai
cd /opt/pingusolarai
cp .env.production.example .env
cp backend/.env.example backend/.env
```

Edit `.env`:

```env
APP_DOMAIN=app.example.com
```

Edit `backend/.env` for production. At minimum:

```env
ENVIRONMENT=production
TELEGRAM_PUBLIC_BASE_URL=https://app.example.com
TWILIO_PUBLIC_BASE_URL=https://app.example.com
```

Keep mock mode enabled until the public deployment is confirmed healthy. Then
switch real integrations on deliberately.

## 4. Start

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f caddy backend
```

Check:

```bash
curl -fsS https://app.example.com/health
```

For a temporary IP-only test with `APP_DOMAIN=:80`, use:

```bash
curl -fsS http://YOUR_VULTR_IP/health
```

## 5. Telegram Webhook

After `TELEGRAM_BOT_TOKEN`, `TELEGRAM_PUBLIC_BASE_URL`, and optionally
`TELEGRAM_WEBHOOK_SECRET` are set:

```bash
curl -X POST https://app.example.com/api/telegram/set-webhook
curl -X POST https://app.example.com/api/telegram/control/set-webhook
```

## Updates

Upload the changed files or pull your Git branch on the server, then run:

```bash
cd /opt/pingusolarai
docker compose up -d --build
docker compose logs -f --tail=100
```
