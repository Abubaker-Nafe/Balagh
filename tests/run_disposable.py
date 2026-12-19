"""Run pytest against a temporary loopback PostgreSQL, with live integrations disabled."""

import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    name = f"balagh-verification-{uuid4().hex[:8]}"
    password = uuid4().hex
    subprocess.run(
        [
            "docker", "run", "--rm", "-d", "--name", name,
            "--label", "balagh.disposable=verification", "--memory", "384m",
            "--publish", "127.0.0.1::5432", "--env", "POSTGRES_USER=balagh",
            "--env", f"POSTGRES_PASSWORD={password}", "--env", "POSTGRES_DB=balagh_test",
            "pgvector/pgvector:pg17",
        ],
        check=True, cwd=root, stdout=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            ready = subprocess.run(
                ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1",
                 "-U", "balagh", "-d", "balagh_test"], check=False, stdout=subprocess.DEVNULL,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.3)
        else:
            raise SystemExit("Disposable PostgreSQL did not become ready.")
        binding = subprocess.check_output(["docker", "port", name, "5432/tcp"], text=True).strip()
        host, port = binding.rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdecimal():
            raise SystemExit("The disposable PostgreSQL port must be bound to IPv4 loopback.")
        url = f"postgresql+psycopg://balagh:{password}@127.0.0.1:{port}/balagh_test"
        environment = dict(
            os.environ,
            DATABASE_URL=url, TEST_DATABASE_URL=url, SUPABASE_DATABASE_URL=url,
            ANALYTICS_DATABASE_URL="", TELEGRAM_BOT_TOKEN="", TELEGRAM_TEST_CHAT_IDS="",
            TELEGRAM_PUBLIC_ACCESS_ENABLED="false",
            TELEGRAM_WEBHOOK_SECRET="fixture-webhook-only", GROQ_API_KEY="",
            GROQ_USAGE_ENABLED="false", GROQ_MODEL_RATES_USD="{}",
            DUPLICATE_EMBEDDINGS_ENABLED="false", REPORT_EMBEDDING_CACHE_ENABLED="false",
            PILOT_WORKFLOW_ENABLED="false", KNOWLEDGE_BASE_ENABLED="false",
            JENIN_RAG_ENABLED="false", JENIN_MODEL_ALLOW_DOWNLOAD="false", JENIN_SYNC_ADMIN_USERNAME="",
            STAFF_AGENT_JOBS_ENABLED="false", WORKER_HEALTH_ENABLED="false",
            MUNICIPAL_AI_SETTINGS_ENABLED="false", APP_BASE_URL="", MAP_TILE_URL="",
            DEMO_REVIEWER_USERNAME="fixture-reviewer", DEMO_REVIEWER_PASSWORD="fixture-password-123",
            PILOT_ADMIN_USERNAME="fixture-admin", PILOT_ADMIN_PASSWORD="fixture-password-123",
        )
        for setting in ("DATABASE_SCHEMA", "GROQ_DAILY_REQUEST_LIMIT", "GROQ_MONTHLY_REQUEST_LIMIT"):
            environment.pop(setting, None)
        print("Disposable PostgreSQL ready. Live database and provider credentials are isolated.", flush=True)
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", *sys.argv[1:]],
            cwd=root, env=environment, check=False,
        )
        return result.returncode
    finally:
        subprocess.run(["docker", "stop", name], check=False, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit(main())
