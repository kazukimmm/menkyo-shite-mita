# 免許返納リハーサル 画面（開発サーバー。ビルドの起点はリポジトリのルート）
FROM node:22.24.0-bookworm-slim

WORKDIR /app
COPY package.json package-lock.json ./
COPY packages/contracts/package.json packages/contracts/package.json
COPY apps/web/package.json apps/web/package.json
COPY infra/package.json infra/package.json
RUN npm ci --workspace apps/web --include-workspace-root

COPY eslint.config.mjs ./
COPY apps/web apps/web

EXPOSE 5173
CMD ["npm", "run", "dev", "-w", "apps/web", "--", "--host", "0.0.0.0"]
