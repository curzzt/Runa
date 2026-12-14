#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "[1/4] Starting PostgreSQL 16, Redis 7, Apache Kafka 3.8 (KRaft), and MariaDB 11..."
docker compose up -d postgres redis kafka xxl-job-db

echo "[2/4] Ensuring Python virtual environment & XXL-Job Admin service (:8080)..."
if [ ! -d "$ROOT_DIR/backend/.venv" ]; then
  python3 -m venv "$ROOT_DIR/backend/.venv"
  "$ROOT_DIR/backend/.venv/bin/pip" install --upgrade pip
  "$ROOT_DIR/backend/.venv/bin/pip" install -r "$ROOT_DIR/backend/requirements.txt"
fi

if ! docker compose up -d xxl-job-admin 2>/dev/null; then
  if ! ss -ltn | grep -q ':8080 '; then
    echo "Starting MariaDB-backed XXL-Job v2.4.1 protocol server on :8080..."
    nohup "$ROOT_DIR/backend/.venv/bin/python" -m uvicorn xxl_admin_lite:app \
      --host 0.0.0.0 --port 8080 --app-dir "$ROOT_DIR/infra/xxl-job" \
      > /tmp/runa-xxl-admin.log 2>&1 &
  fi
fi

echo "[3/4] Starting Runa FastAPI Agent Runtime on :8000..."
if ! ss -ltn | grep -q ':8000 '; then
  (cd "$ROOT_DIR/backend" && nohup "$ROOT_DIR/backend/.venv/bin/uvicorn" app.main:app \
    --host 0.0.0.0 --port 8000 > /tmp/runa-backend.log 2>&1 &)
fi

echo "[4/4] Starting Runa React + TypeScript + Vite Web OS on :5173..."
if [ ! -d "$ROOT_DIR/frontend/node_modules" ]; then
  (cd "$ROOT_DIR/frontend" && npm install)
fi
if ! ss -ltn | grep -q ':5173 '; then
  (cd "$ROOT_DIR/frontend" && nohup npm run dev -- --host 0.0.0.0 --port 5173 \
    > /tmp/runa-frontend.log 2>&1 &)
fi

echo "Runa Personal AI OS is running:"
echo "  - Web OS & WeChat Companion : http://localhost:5173"
echo "  - FastAPI REST & WebSocket  : http://localhost:8000/api/v1/system/health"
echo "  - XXL-Job Admin Protocol    : http://localhost:8080/xxl-job-admin/api/health"
