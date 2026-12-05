FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml alembic.ini ./
COPY balagh ./balagh
COPY migrations ./migrations
RUN pip install --no-cache-dir . && useradd --system --no-create-home balagh

USER balagh
EXPOSE 8000
CMD ["uvicorn", "balagh.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
