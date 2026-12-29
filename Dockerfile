FROM scratch AS localnpm
FROM scratch AS folio_wheels
FROM node:22-bookworm-slim AS static
WORKDIR /site
ENV NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_DEMO=true
ARG NEXT_PUBLIC_REPO_URL=https://github.com/Natsuyoi/folio
COPY frontend/package*.json ./
RUN --mount=type=bind,from=localnpm,target=/packages \
    if [ -f /packages/package-lock.json ]; then cp /packages/package-lock.json . && npm ci --offline --no-audit --no-fund; else npm ci --no-audit --no-fund; fi
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data MODEL_PROVIDER=openai EMBEDDING_MODEL=local-hash-v1 MIN_SCORE=0.17
COPY backend/requirements.txt .
RUN --mount=type=bind,from=folio_wheels,target=/wheels \
    if [ -f /wheels/requirements.lock ]; then pip install --no-index --find-links=/wheels --require-hashes -r /wheels/requirements.lock; else pip install --no-cache-dir -r requirements.txt; fi && \
    pip check && useradd --uid 10001 --create-home folio && mkdir /data && chown folio /data
COPY backend/app ./app
COPY --from=static /site/out ./static
USER folio
EXPOSE 10000
CMD ["sh","-c","exec uvicorn app.public:app --host 0.0.0.0 --port ${PORT:-10000} --no-access-log"]
