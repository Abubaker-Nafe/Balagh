FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ARG BALAGH_BUILD_EMBEDDINGS=false
ENV FASTEMBED_CACHE_PATH=/opt/balagh/embeddings
WORKDIR /app
COPY pyproject.toml alembic.ini ./
COPY backend ./backend
COPY frontend ./frontend
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --no-create-home balagh \
    && if [ "$BALAGH_BUILD_EMBEDDINGS" = "true" ]; then \
        pip install --no-cache-dir '.[embeddings]' \
        && python -c 'from balagh.triage.embeddings import FastEmbedProvider; FastEmbedProvider(download=True)' \
        && chown -R balagh:balagh "$FASTEMBED_CACHE_PATH"; \
    else \
        pip install --no-cache-dir .; \
    fi

USER balagh
EXPOSE 8000
CMD ["uvicorn", "balagh.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
