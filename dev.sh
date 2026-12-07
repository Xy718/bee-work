#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_DIR="$ROOT_DIR/server"
WEB_DIR="$ROOT_DIR/web"
USE_DOCKER_PG=false
FRESH_INSTALL=false

for arg in "$@"; do
  case "$arg" in
    --docker-pg) USE_DOCKER_PG=true ;;
    --fresh) FRESH_INSTALL=true ;;
  esac
done

cleanup() {
  echo ""
  echo "[bee-work] 正在停止本地开发服务..."
  jobs -p | xargs -r kill 2>/dev/null || true
}
trap cleanup EXIT INT TERM

if [ "$USE_DOCKER_PG" = true ]; then
  if ! docker ps -a --format '{{.Names}}' | grep -qx 'bee-work-dev-pg'; then
    echo "[bee-work] 创建本地 PostgreSQL 开发容器 (127.0.0.1:55432)..."
    docker run -d \
      --name bee-work-dev-pg \
      -e POSTGRES_USER=beework \
      -e POSTGRES_PASSWORD=beework_dev_pw \
      -e POSTGRES_DB=beework \
      -p 127.0.0.1:55432:5432 \
      postgres:16-alpine >/dev/null
  else
    docker start bee-work-dev-pg >/dev/null || true
  fi
  echo "[bee-work] 等待 PostgreSQL 就绪..."
  for _ in $(seq 1 30); do
    if docker exec bee-work-dev-pg pg_isready -U beework -d beework >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  export DATABASE_URL="${DATABASE_URL:-postgresql+asyncpg://beework:beework_dev_pw@127.0.0.1:55432/beework}"
fi

if [ ! -f "$SERVER_DIR/.env" ] && [ -f "$SERVER_DIR/.env.example" ]; then
  cp "$SERVER_DIR/.env.example" "$SERVER_DIR/.env"
fi

echo "[bee-work] 同步后端依赖..."
(cd "$SERVER_DIR" && uv sync)

if [ "$FRESH_INSTALL" = true ] || [ ! -d "$WEB_DIR/node_modules" ]; then
  echo "[bee-work] 安装前端依赖..."
  (cd "$WEB_DIR" && npm install)
fi

echo "[bee-work] 启动 Server (http://127.0.0.1:4510)..."
(cd "$SERVER_DIR" && uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 4510) &

echo "[bee-work] 启动 Web (http://127.0.0.1:4517)..."
(cd "$WEB_DIR" && npm run dev -- --host 127.0.0.1 --port 4517) &

wait
