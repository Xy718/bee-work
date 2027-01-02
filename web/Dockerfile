FROM node:22-slim AS builder

WORKDIR /web
ENV NODE_OPTIONS="--max-old-space-size=768"
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/ ./
RUN node scripts/check-i18n.mjs && node scripts/check-skeletons.mjs && npx vite build

FROM nginx:1.27-alpine
COPY deploy/nginx.gateway.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /web/dist /usr/share/nginx/html
EXPOSE 80
