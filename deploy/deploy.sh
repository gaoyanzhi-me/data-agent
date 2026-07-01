#!/bin/bash
# ============================================================================
# data_agent 一键部署脚本
# 用法:
#   bash deploy.sh              # 构建镜像 + 启动
#   bash deploy.sh --no-build   # 仅重启（代码无变化的场景）
#   bash deploy.sh stop         # 停止服务
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
SERVICE_NAME="data-agent"

cd "$PROJECT_DIR"

echo "========================================"
echo "  data_agent 部署脚本"
echo "  $(date '+%Y-%m-%d %H:%M:%S')"
echo "========================================"

# ---- 停止服务 ----
if [ "${1:-}" = "stop" ]; then
    echo "==> 停止服务..."
    docker stop -t 10 "$SERVICE_NAME" 2>/dev/null || true
    docker rm "$SERVICE_NAME" 2>/dev/null || true
    echo "已停止"
    exit 0
fi

# ---- 1. 检查环境变量 ----
if [ ! -f ".env" ]; then
    echo "[错误] 缺少 .env，请先创建环境变量文件"
    exit 1
fi
echo "[1/3] 环境变量文件已就绪"

# ---- 2. 构建 Docker 镜像 ----
if [ "${1:-}" != "--no-build" ]; then
    echo "[2/3] 构建 Docker 镜像..."
    docker build -t data-agent:latest .
else
    echo "[2/3] 跳过镜像构建 (--no-build)"
fi

# ---- 3. 启动 ----
echo "[3/3] 启动服务..."
bash "${SCRIPT_DIR}/start.sh"
