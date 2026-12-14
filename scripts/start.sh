#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

RUNA_API_PORT="${RUNA_API_PORT:-8000}"
RUNA_WEB_PORT="${RUNA_WEB_PORT:-15173}"
export VITE_API_PORT="$RUNA_API_PORT"
export RUNA_API_ORIGIN="http://127.0.0.1:${RUNA_API_PORT}"

# Cross-platform port probe (works on both macOS and Linux without requiring ss or lsof)
port_listening() {
  local port="$1"
  python3 - "$port" <<'PY' >/dev/null 2>&1
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(0.4)
ok = s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0
s.close()
sys.exit(0 if ok else 1)
PY
}

wait_for_port() {
  local port="$1"
  local name="$2"
  local log_file="$3"
  local retries=40
  while [ "$retries" -gt 0 ]; do
    if port_listening "$port"; then
      return 0
    fi
    sleep 0.5
    retries=$((retries - 1))
  done
  echo "ERROR: ${name} failed to listen on 127.0.0.1:${port}. Recent logs (${log_file}):"
  tail -n 30 "$log_file" 2>/dev/null || true
  return 1
}

echo "[1/4] Checking Docker middleware stack (PostgreSQL 16 / Redis 7 / Kafka KRaft / MariaDB)..."
DOCKER_READY=0
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  if docker compose up -d postgres redis kafka xxl-job-db; then
    DOCKER_READY=1
  else
    echo "WARN: docker compose up failed; falling back to local SQLite + In-Memory Bus mode."
  fi
else
  echo "INFO: Docker daemon not running on this machine -> automatically using Runa Zero-Container Fallback Mode (SQLite + In-Memory Lock/EventBus + APScheduler)."
fi

echo "[2/4] Preparing Python virtual environment..."
if [ ! -d "$ROOT_DIR/backend/.venv" ]; then
  python3 -m venv "$ROOT_DIR/backend/.venv"
  "$ROOT_DIR/backend/.venv/bin/pip" install --upgrade pip
  "$ROOT_DIR/backend/.venv/bin/pip" install -r "$ROOT_DIR/backend/requirements.txt"
fi

if [ "$DOCKER_READY" -eq 1 ]; then
  if ! docker compose up -d xxl-job-admin 2>/dev/null; then
    if ! port_listening 8080; then
      echo "Starting MariaDB-backed XXL-Job v2.4.1 protocol server on :8080..."
      nohup "$ROOT_DIR/backend/.venv/bin/python" -m uvicorn xxl_admin_lite:app \
        --host 0.0.0.0 --port 8080 --app-dir "$ROOT_DIR/infra/xxl-job" \
        > /tmp/runa-xxl-admin.log 2>&1 &
    fi
  fi
fi

echo "[3/4] Starting Runa FastAPI Agent Runtime on 127.0.0.1:${RUNA_API_PORT}..."
if port_listening "$RUNA_API_PORT"; then
  echo "  -> Port ${RUNA_API_PORT} is already listening."
else
  (
    cd "$ROOT_DIR/backend"
    nohup "$ROOT_DIR/backend/.venv/bin/uvicorn" app.main:app \
      --host 0.0.0.0 --port "$RUNA_API_PORT" > /tmp/runa-backend.log 2>&1 &
  )
  wait_for_port "$RUNA_API_PORT" "Runa FastAPI Backend" "/tmp/runa-backend.log"
fi

echo "[4/4] Starting Runa React + TypeScript + Vite Web OS on 127.0.0.1:${RUNA_WEB_PORT}..."
if [ ! -d "$ROOT_DIR/frontend/node_modules" ]; then
  (cd "$ROOT_DIR/frontend" && npm install)
fi
if port_listening "$RUNA_WEB_PORT"; then
  echo "  -> Port ${RUNA_WEB_PORT} is already listening."
else
  (
    cd "$ROOT_DIR/frontend"
    nohup npm run dev -- --host 0.0.0.0 --port "$RUNA_WEB_PORT" \
      > /tmp/runa-frontend.log 2>&1 &
  )
  wait_for_port "$RUNA_WEB_PORT" "Runa Vite Frontend" "/tmp/runa-frontend.log"
fi

echo ""
echo "================================================================"
echo "✅ Runa Personal AI OS started successfully!"
echo "  - Web OS & WeChat Companion : http://127.0.0.1:${RUNA_WEB_PORT}"
echo "  - FastAPI Health Endpoint   : http://127.0.0.1:${RUNA_API_PORT}/api/v1/system/health"
echo "  - Logs                      : /tmp/runa-backend.log , /tmp/runa-frontend.log"
echo "================================================================"
