# Install the shared Python application and bundled frontend once for both services.
FROM python:3.12-slim AS application

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml alembic.ini ./
COPY backend ./backend
COPY frontend ./frontend
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --no-create-home balagh \
    && pip install --no-cache-dir .

USER balagh
EXPOSE 8000
CMD ["uvicorn", "balagh.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

# The Worker adds local model dependencies and can pre-cache the multilingual model.
FROM application AS worker
USER root
ARG BALAGH_BUILD_EMBEDDINGS=false
ENV FASTEMBED_CACHE_PATH=/opt/balagh/embeddings
ENV JENIN_MODEL_CACHE=/opt/balagh/e5
RUN mkdir -p "$FASTEMBED_CACHE_PATH" "$JENIN_MODEL_CACHE" \
    && pip install --no-cache-dir '.[jenin]' \
    && if [ "$BALAGH_BUILD_EMBEDDINGS" = "true" ]; then \
        pip install --no-cache-dir '.[embeddings]' \
        && python -c 'from balagh.triage.embeddings import FastEmbedProvider; FastEmbedProvider(download=True)'; \
    fi \
    && chown -R balagh:balagh /opt/balagh
USER balagh
CMD ["python", "-m", "balagh.worker"]

# The final target is the lightweight HTTP service used by Render.
FROM application AS api
