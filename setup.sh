#!/usr/bin/env bash
set -euo pipefail

echo "============================================================"
echo "  SciScout — Quick Setup Wizard"
echo "============================================================"

if ! command -v docker >/dev/null 2>&1; then
  echo "Error: Docker is not installed. Please install Docker Engine / Docker Desktop first."
  exit 1
fi

mkdir -p data

if [ ! -f .env ]; then
  cp .env.example .env
  echo "[✓] Created .env from .env.example"
fi

if [ ! -f data/profile.json ]; then
  cp config/profile.example.json data/profile.json
  echo "[✓] Created data/profile.json from config/profile.example.json"
fi

if [ ! -f data/master_cv.json ]; then
  cp config/master_cv.example.json data/master_cv.json
  echo "[✓] Created data/master_cv.json from config/master_cv.example.json"
fi

echo ""
read -r -p "Do you already have an n8n instance running? [y/N]: " HAS_N8N
HAS_N8N=${HAS_N8N:-N}

if [[ "$HAS_N8N" =~ ^[Yy]$ ]]; then
  read -r -p "Enter your existing n8n base URL [http://host.docker.internal:5678]: " N8N_BASE
  N8N_BASE=${N8N_BASE:-http://host.docker.internal:5678}
  N8N_BASE=${N8N_BASE%/}
  sed -i.bak "s|^N8N_BASE_URL=.*|N8N_BASE_URL=${N8N_BASE}|" .env && rm -f .env.bak
  sed -i.bak "s|^N8N_SCAN_WEBHOOK_URL=.*|N8N_SCAN_WEBHOOK_URL=${N8N_BASE}/webhook/sciscout-scan|" .env && rm -f .env.bak
  echo "[i] Starting SciScout container..."
  docker compose up -d --build
else
  sed -i.bak "s|^N8N_BASE_URL=.*|N8N_BASE_URL=http://n8n:5678|" .env && rm -f .env.bak
  sed -i.bak "s|^N8N_SCAN_WEBHOOK_URL=.*|N8N_SCAN_WEBHOOK_URL=http://n8n:5678/webhook/sciscout-scan|" .env && rm -f .env.bak
  echo "[i] Starting SciScout + bundled n8n containers..."
  docker compose --profile with-n8n up -d --build
fi

echo ""
echo "============================================================"
echo "  SciScout is running!"
echo "  • Web Board:  http://localhost:8080"
if [[ ! "$HAS_N8N" =~ ^[Yy]$ ]]; then
  echo "  • n8n Editor: http://localhost:5678"
fi
echo ""
echo "  Next steps (takes ~2 minutes):"
echo "  1. Open http://localhost:8080 -> click '⚙️ Profile & Search Config'"
echo "     and paste your CV summary, target roles, and email."
echo "  2. In n8n, import the workflows in: n8n/ (01 through 06)"
echo "  3. Attach your OpenRouter API Key credential (+ optional SMTP)"
echo "     in the workflow, click Publish/Active, and hit '↻ Scan Fresh Jobs'!"
echo "============================================================"
