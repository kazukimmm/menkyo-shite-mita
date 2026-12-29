# syntax=docker/dockerfile:1.7
# pipeline（取り込み・前処理・一括計算）。ビルドの起点はリポジトリのルート
#   docker build -f pipeline/Dockerfile -t rehearsal/pipeline .
#   docker run --rm rehearsal/pipeline rehearsal-pipeline all --region sample
# OTP のグラフ作り（--runner java）と gtfs-validator のために Java を入れる。
FROM eclipse-temurin:25.0.5.1_2-jre AS jre

FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    JAVA_HOME=/opt/java/openjdk \
    PATH="/opt/venv/bin:/opt/java/openjdk/bin:$PATH" \
    REHEARSAL_ROOT=/app \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8

COPY --from=jre /opt/java/openjdk /opt/java/openjdk

# 依存だけ先に入れる（キャッシュを効かせる）
COPY pyproject.toml uv.lock .python-version ./
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY pipeline/pyproject.toml pipeline/pyproject.toml
RUN mkdir -p services/api/src/rehearsal pipeline/src/rehearsal_pipeline \
    && touch services/api/src/rehearsal/__init__.py pipeline/src/rehearsal_pipeline/__init__.py \
    && uv sync --frozen --no-dev --package rehearsal-pipeline

# OTP の jar（pipeline/src/rehearsal_pipeline/otp.py の OTP_JAR_URL・OTP_JAR_SHA256 と同じ。sha256 を確かめて置く）
ADD --checksum=sha256:8acd28081f859cfbb4a18a7979789fc02d472f229ce656167f3da5971eea7990 \
    https://github.com/opentripplanner/OpenTripPlanner/releases/download/v2.10.0/otp-shaded-2.10.0.jar \
    /app/.cache/otp/otp-shaded-2.10.0.jar

COPY services/api services/api
COPY pipeline pipeline
COPY config config
COPY data data
COPY infra/otp/build-config.json infra/otp/router-config.json infra/otp/

RUN useradd --system --uid 10001 --home-dir /app app \
    && mkdir -p var infra/otp/graphs data/work \
    && chown -R app /app/var /app/infra/otp /app/data/work /app/.cache
USER app
CMD ["rehearsal-pipeline", "--help"]
