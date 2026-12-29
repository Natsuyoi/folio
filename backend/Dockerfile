FROM scratch AS folio_wheels
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /srv
COPY requirements.txt .
RUN --mount=type=bind,from=folio_wheels,target=/wheels \
    if [ -f /wheels/requirements.lock ]; then \
      pip install --no-cache-dir --no-index --find-links=/wheels --require-hashes -r /wheels/requirements.lock && \
      pip install --no-index --find-links=/wheels -r requirements.txt; \
    else pip install --no-cache-dir --timeout 90 --retries 5 -r requirements.txt; fi && \
    pip check && useradd --uid 10001 --create-home folio && mkdir /data && chown folio /data
COPY app ./app
USER folio
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log","--forwarded-allow-ips","*"]
