# ============================================================================
# data_agent Dockerfile — 单阶段构建（前端本地预构建后上传）
# 前端: 在本地执行 `cd web && npm run build`，上传 web/dist/ 到服务器
# 后端: python:3.12-slim + gunicorn/UvicornWorker
# ============================================================================
FROM python:3.12-slim

WORKDIR /app

# 安装系统依赖（curl 用于 HEALTHCHECK）
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# 使用预下载的 uv 二进制（跳过 pip install，避免 PyPI 超时）
# 构建前需将 uv 二进制文件放在项目根目录：uv-bin
# 下载地址: https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-unknown-linux-gnu.tar.gz
COPY uv-bin /usr/local/bin/uv
RUN chmod +x /usr/local/bin/uv

# PyPI 镜像源（国内部署必需，否则 uv sync 下载超时）
# 可选: https://mirrors.cloud.tencent.com/pypi/simple/ (腾讯云，默认)
#       https://mirrors.aliyun.com/pypi/simple/        (阿里云)
#       https://pypi.tuna.tsinghua.edu.cn/simple/      (清华)
ARG PYPI_MIRROR=https://mirrors.cloud.tencent.com/pypi/simple/
ENV UV_INDEX_URL=${PYPI_MIRROR}

# 复制依赖声明 + lock 文件，锁定版本保证可复现构建
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen

# 复制应用代码
COPY app/      app/
COPY conf/     conf/
COPY skills/   skills/
COPY main.py   ./

# 复制前端构建产物（需先在本地执行 `cd web && npm run build` 并上传 web/dist/）
COPY web/dist/ web/dist/

# 创建非 root 用户
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

# 将 uv 管理的虚拟环境加入 PATH
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/docs || exit 1

# Gunicorn + UvicornWorker，2 个 worker（部门级规模足够）
# 可通过 DOCKER_WORKERS 环境变量覆盖 worker 数量
CMD gunicorn -k uvicorn.workers.UvicornWorker \
    -w ${DOCKER_WORKERS:-2} \
    --bind 0.0.0.0:8000 \
    --access-logfile - \
    --error-logfile - \
    main:app
