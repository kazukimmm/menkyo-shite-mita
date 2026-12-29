# syntax=docker/dockerfile:1
# 免許返納リハーサル API（ビルドの起点はリポジトリのルート）
#   本番（ECS）用：docker build -f services/api/Dockerfile -t rehearsal/api .
#   手元（docker compose）用：target: dev（ソースを読み直す --reload 付き）
FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim AS base

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    REHEARSAL_ROOT=/app \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8

# 依存だけ先に入れる（キャッシュを効かせる）
COPY pyproject.toml uv.lock .python-version ./
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY pipeline/pyproject.toml pipeline/pyproject.toml
RUN mkdir -p services/api/src/rehearsal pipeline/src/rehearsal_pipeline \
    && touch services/api/src/rehearsal/__init__.py pipeline/src/rehearsal_pipeline/__init__.py \
    && uv sync --frozen --no-dev --package rehearsal

COPY services/api services/api
COPY config config
COPY data data
EXPOSE 8000

# 手元用：ソースを変えると読み直す
FROM base AS dev
CMD ["uvicorn", "rehearsal.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "services/api/src", "--reload", "--reload-dir", "services/api/src"]

# 本番用（既定）：root で動かさない
FROM base AS prod
# 結果の置き場（名前付きボリューム）は、ここの持ち主を引き継ぐ
RUN useradd --system --uid 10001 app \
    && mkdir -p var/cache/results var/storage var/release \
    && chown app var/cache/results
USER app
CMD ["uvicorn", "rehearsal.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "services/api/src", "--no-proxy-headers"]
