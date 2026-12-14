"""Exercise private-schema recovery using two network-isolated PostgreSQL containers."""

import argparse
import hashlib
import subprocess
import time
from contextlib import contextmanager
from uuid import uuid4

DATABASE = "balagh_recovery_rehearsal"
POSTGRES_IMAGE = "pgvector/pgvector:pg17"
PREPARE_EXTENSIONS = """
CREATE SCHEMA extensions;
CREATE EXTENSION vector WITH SCHEMA extensions;
CREATE EXTENSION pg_trgm WITH SCHEMA extensions;
"""
SEED = """
INSERT INTO telegram_chats (id) VALUES (5123456789);
INSERT INTO citizen_accounts (telegram_user_id) VALUES (5123456789);
INSERT INTO staff_users (municipality_id, username, password_hash, role)
VALUES ('demo', 'recovery-fixture', 'synthetic-no-sign-in', 'admin');
INSERT INTO report_drafts (id, chat_id, state, version, category, description, input_method)
VALUES ('00000000-0000-4000-8000-000000000001', 5123456789, 'submitted', 1,
        'roads', 'Synthetic pothole at Cedar School', 'text');
INSERT INTO reports (municipality_id, draft_id, category, description, citizen_id,
                     input_method, latitude, longitude, version)
SELECT 'demo', id, category, description, chat_id, input_method, 31.5311, 35.095, 1 FROM report_drafts;
INSERT INTO report_events (report_id, action, actor_citizen_id)
SELECT id, 'submitted', citizen_id FROM reports;
INSERT INTO telegram_jobs (event_key, kind, report_id, payload)
SELECT 'rehearsal:receipt', 'message', id, jsonb_build_object('chat_id', citizen_id, 'text', 'Synthetic receipt') FROM reports;
INSERT INTO telegram_delivery_attempts (job_id, attempt, outcome, recorded_at, telegram_message_id)
SELECT id, 1, 'sent', now(), 123 FROM telegram_jobs WHERE event_key = 'rehearsal:receipt';
INSERT INTO municipal_audit (municipality_id, actor_id, subject_id, action, before, after)
SELECT 'demo', staff_users.id, reports.id, 'category_updated', '{}', '{"synthetic":true}'
FROM staff_users CROSS JOIN reports WHERE username = 'recovery-fixture';
"""
SNAPSHOT = r"""
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL TIME ZONE 'UTC';
SELECT format(
  'SELECT %L, count(*), md5(coalesce(string_agg(item, '''' ORDER BY item), '''')) '
  'FROM (SELECT md5(to_jsonb(t)::text) AS item FROM balagh.%I t) contents', table_name, table_name
)
FROM information_schema.tables
WHERE table_schema = 'balagh' AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'
ORDER BY table_name
\gexec
SELECT 'sequence:' || sequencename, coalesce(last_value, 0)
FROM pg_sequences WHERE schemaname = 'balagh' ORDER BY sequencename;
COMMIT;
"""
VERIFY_RESTORED = """
DO $$
BEGIN
  IF (SELECT version_num FROM alembic_version) IS DISTINCT FROM '0027' OR NOT EXISTS (
    SELECT 1 FROM reports
    JOIN report_events ON report_events.report_id = reports.id
    JOIN telegram_jobs ON telegram_jobs.report_id = reports.id
    JOIN telegram_delivery_attempts ON telegram_delivery_attempts.job_id = telegram_jobs.id
    WHERE description = 'Synthetic pothole at Cedar School' AND input_method = 'text'
      AND event_key = 'rehearsal:receipt' AND outcome = 'sent'
  ) THEN
    RAISE EXCEPTION 'Restored revision or linked fixtures did not match';
  END IF;
  BEGIN
    UPDATE report_events SET action = 'changed';
    RAISE EXCEPTION 'The report audit allowed an update';
  EXCEPTION WHEN SQLSTATE '55000' THEN NULL;
  END;
  BEGIN
    DELETE FROM municipal_audit;
    RAISE EXCEPTION 'The municipal audit allowed a delete';
  EXCEPTION WHEN SQLSTATE '55000' THEN NULL;
  END;
  BEGIN
    TRUNCATE telegram_delivery_attempts;
    RAISE EXCEPTION 'The delivery audit allowed truncate';
  EXCEPTION WHEN SQLSTATE '55000' THEN NULL;
  END;
  BEGIN
    UPDATE reports SET status = 'resolved';
    RAISE EXCEPTION 'The legacy workflow accepted an invalid status';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    UPDATE reports SET citizen_id = 1;
    RAISE EXCEPTION 'The report allowed a missing citizen';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
END $$;
"""
MIGRATE = """
import sys
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from balagh.db import open_database

revision = sys.argv[1]
url = sys.stdin.readline().strip()
engine = open_database(url)
try:
    with engine.connect() as connection:
        config = Config('/app/alembic.ini')
        config.attributes['connection'] = connection
        command.upgrade(config, revision)
        if revision in ('head', ScriptDirectory.from_config(config).get_current_head()):
            command.check(config)
finally:
    engine.dispose()
"""


def docker(*args, data=None, check=True):
    result = subprocess.run(["docker", *args], check=False, input=data, capture_output=True, timeout=120)
    if check and result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
    return result


@contextmanager
def postgres(label):
    suffix = uuid4().hex[:10]
    password = uuid4().hex
    container = docker(
        "run", "--pull", "never", "--rm", "-d", "--network", "none", "--memory", "320m",
        "--name", f"balagh-recovery-{label}-{suffix}", "--env", "POSTGRES_USER=balagh",
        "--env", f"POSTGRES_PASSWORD={password}", "--env", f"POSTGRES_DB={DATABASE}", POSTGRES_IMAGE,
    ).stdout.decode("ascii").strip()
    try:
        for _ in range(60):
            if docker("exec", container, "pg_isready", "-h", "127.0.0.1", "-U", "balagh", "-d", DATABASE, check=False).returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError(f"Disposable {label} PostgreSQL failed to start.")
        sql(container, PREPARE_EXTENSIONS)
        yield container, password
    finally:
        docker("stop", container)


def sql(container, script):
    return docker(
        "exec", "-i", container, "psql", "-U", "balagh", "-d", DATABASE, "-X", "-qAt",
        "-v", "ON_ERROR_STOP=1", data=("SET search_path TO balagh, extensions;\n" + script).encode("utf-8"),
    ).stdout.decode("utf-8").strip()


def migrate(api_image, container, password, revision):
    # The migration helper can reach only the disposable container's own loopback.
    url = f"postgresql+psycopg://balagh:{password}@127.0.0.1:5432/{DATABASE}?options=-csearch_path%3Dbalagh"
    docker(
        "run", "--pull", "never", "--rm", "-i", "--network", f"container:{container}",
        "--memory", "384m", "--workdir", "/app", "--entrypoint", "python", api_image,
        "-B", "-c", MIGRATE, revision, data=f"{url}\n".encode("ascii"),
    )


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-image", default="balagh:local", help="locally built API image with migration 0028")
    options = parser.parse_args()
    with postgres("source") as (source, password):
        sql(source, "CREATE SCHEMA balagh;")
        migrate(options.api_image, source, password, "0027")
        sql(source, SEED)
        expected = sql(source, SNAPSHOT)
        require("reports|1|" in expected and "municipal_audit|1|" in expected, "The archive fixture did not seed.")
        dump_started = time.monotonic()
        archive = docker("exec", source, "pg_dump", "-U", "balagh", "--format=custom", "--schema=balagh", DATABASE).stdout
        checksum = hashlib.sha256(archive).hexdigest()
        dump_seconds = time.monotonic() - dump_started
        sql(source, "INSERT INTO telegram_jobs (event_key, kind, payload) VALUES ('rehearsal:after-backup', 'message', '{}');")

    outage_started = time.monotonic()
    with postgres("restore") as (target, password):
        corrupt = b"INVALID" + archive[7:]
        require(hashlib.sha256(corrupt).hexdigest() != checksum, "Corruption was missed by the checksum.")
        bad = docker("exec", "-i", target, "pg_restore", "--list", data=corrupt, check=False)
        require(bad.returncode != 0, "pg_restore accepted an invalid archive header.")
        restore_started = time.monotonic()
        docker(
            "exec", "-i", target, "pg_restore", "-U", "balagh", "--no-owner", "--no-acl",
            "--exit-on-error", "--single-transaction", "--dbname", DATABASE, data=archive,
        )
        restore_seconds = time.monotonic() - restore_started
        require(sql(target, SNAPSHOT) == expected, "Restored table data or sequences differ from the source.")
        sql(target, VERIFY_RESTORED)
        recovery_seconds = time.monotonic() - outage_started
        migrate(options.api_image, target, password, "0028")
        require(sql(target, "SELECT version_num FROM alembic_version;") == "0028", "Wrong restored migration revision.")
        require(sql(target, SNAPSHOT) == expected, "Migration changed existing data or sequences.")
        registered = sql(target, """
            INSERT INTO telegram_jobs (event_key, kind, payload) VALUES
                ('rehearsal:policy', 'staff_policy', '{}'),
                ('rehearsal:analytics', 'staff_analytics', '{}'),
                ('rehearsal:sync', 'jenin_sync', '{}');
            SELECT count(*) FROM telegram_jobs WHERE id > (SELECT id FROM telegram_jobs WHERE event_key = 'rehearsal:receipt');
        """)
        require(registered == "3", "The upgraded job constraints or restored sequence failed.")

    tables = sum(not line.startswith("sequence:") for line in expected.splitlines())
    print(f"Archive {len(archive)} bytes, SHA-256 {checksum}")
    print(f"Dump {dump_seconds:.3f}s, restore {restore_seconds:.3f}s, verified recovery {recovery_seconds:.3f}s")
    print(f"Matched {tables} private application tables and their sequences. Corruption and unsafe writes rejected.")
    print("The saved receipt survived. The synthetic job written after the recovery point stayed outside the restore.")
    print("Preserved data on 0028 and accepted three new job kinds.")


if __name__ == "__main__":
    main()
