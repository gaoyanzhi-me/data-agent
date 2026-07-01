#!/bin/bash
# ============================================================================
# data_agent 一键部署脚本
# 用法: bash deploy.sh [--no-build]
#   --no-build  跳过 Docker 镜像构建（仅重启，适用于代码无变化的场景）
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

# ---- 1. 检查环境变量 ----
if [ ! -f "/opt/${SERVICE_NAME}/.env" ]; then
    echo "[错误] 缺少 /opt/${SERVICE_NAME}/.env，请先创建环境变量文件"
    echo "  参考模板: ${PROJECT_DIR}/.env.example"
    exit 1
fi
echo "[1/5] 环境变量文件已就绪"

# ---- 2. 构建 Docker 镜像 ----
if [ "${1:-}" != "--no-build" ]; then
    echo "[2/5] 构建 Docker 镜像..."
    docker build -t data-agent:latest .
else
    echo "[2/5] 跳过镜像构建 (--no-build)"
fi

# ---- 3. 安装 / 更新 systemd 服务 ----
echo "[3/5] 配置 systemd 服务..."
sudo cp "${PROJECT_DIR}/deploy/systemd/${SERVICE_NAME}.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAME}"

# ---- 4. 重启服务 ----
echo "[4/5] 重启服务..."
sudo systemctl restart "${SERVICE_NAME}"

# ---- 5. 健康检查 ----
echo "[5/5] 健康检查..."
sleep 3

if curl -sf http://localhost:8000/docs > /dev/null 2>&1; then
    echo ""
    echo "========================================"
    echo "  部署成功！"
    echo "  访问地址: http://$(hostname -I | awk '{print $1}'):8000"
    echo "========================================"
else
    echo ""
    echo "[警告] 健康检查失败，请检查日志:"
    echo "  sudo journalctl -u ${SERVICE_NAME} -f"
    exit 1
fi
