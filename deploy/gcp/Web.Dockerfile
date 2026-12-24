FROM public.ecr.aws/docker/library/node:22-bookworm-slim AS build
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build -- --mode public && npm run build:mcp

FROM public.ecr.aws/docker/library/caddy:2.10-alpine
LABEL org.opencontainers.image.authors="DataShare"
COPY --from=build /web/dist /srv
COPY --from=build /web/dist-mcp/player.html /opt/tingjian/player.html
