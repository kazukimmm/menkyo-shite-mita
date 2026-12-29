# syntax=docker/dockerfile:1
# 本番の入口：画面をビルドし、Caddy で配る（ビルドの起点はリポジトリのルート。compose.prod.yml が使う）
FROM node:22.24.0-bookworm-slim AS web

WORKDIR /app
COPY package.json package-lock.json ./
COPY packages/contracts/package.json packages/contracts/package.json
COPY apps/web/package.json apps/web/package.json
COPY infra/package.json infra/package.json
RUN npm ci --workspace apps/web --include-workspace-root

COPY apps/web apps/web
# 画面は見本の結果（SAMPLE）と型だけをリポジトリのほかの場所から読む
COPY data/fixtures data/fixtures

# VITE_ の値は画面のファイルに書き込まれ、誰でも見られる。秘密の値を入れない
ARG VITE_API_BASE_URL=/api
ARG VITE_MESH_GEOJSON_URL=/data/mesh/all.geojson
# 問い合わせ先（画面に出る）。空なら何も出さない
ARG CONTACT=
RUN npm run build -w apps/web

FROM caddy:2.11.9-alpine
COPY deploy/proxy/Caddyfile /etc/caddy/Caddyfile
COPY --from=web /app/apps/web/dist /srv
