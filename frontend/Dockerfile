FROM scratch AS localnpm
FROM node:22-bookworm-slim AS build
WORKDIR /site
ENV NEXT_TELEMETRY_DISABLED=1
COPY package*.json ./
RUN --mount=type=bind,from=localnpm,target=/packages \
    if [ -f /packages/package-lock.json ]; then \
      cp /packages/package-lock.json package-lock.json && npm ci --offline --no-audit --no-fund; \
    else npm ci --no-audit --no-fund; fi
COPY . .
ARG NEXT_PUBLIC_REPO_URL
ARG NEXT_PUBLIC_API_BASE_URL=/api
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
RUN npm run build

FROM node:22-bookworm-slim
WORKDIR /site
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /site/.next/standalone ./
COPY --from=build --chown=node:node /site/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node","server.js"]
