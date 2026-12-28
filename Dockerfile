FROM node:24.13.1-alpine AS builder
WORKDIR /app/dashboard
COPY dashboard/package*.json ./
RUN npm ci
COPY dashboard/ ./
COPY demo/manifest.json /app/demo/manifest.json
RUN npm run demo
FROM nginxinc/nginx-unprivileged:1.28-alpine
COPY --from=builder /app/demo/dist/ /usr/share/nginx/html/
USER 101
EXPOSE 8080
