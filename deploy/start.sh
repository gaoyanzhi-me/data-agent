#!/bin/bash
# ============================================================================
# data_agent 启动脚本（独立于 systemd）
# 用法: bash deploy/start.sh
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

echo "==> 停止旧容器..."
docker stop -t 10 data-agent 2>/dev/null || true
docker rm data-agent 2>/dev/null || true

echo "==> 启动容器..."
docker run -d \
  --name data-agent \
  --env-file /opt/data-agent/.env \
  -p 8000:8000 \
  -v /opt/data-agent/logs:/app/logs \
  data-agent:latest

sleep 3

if curl -sf http://localhost:8000/docs > /dev/null 2>&1; then
    echo "==> 启动成功"
else
    echo "==> 启动失败，查看日志: docker logs data-agent --tail 20"
    exit 1
fi
