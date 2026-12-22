# Synthetic object-storage tests cover encrypted backup publication, verification failure, retention checks and safe recovery.
import io
import json
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from balagh.backup_database import ARCHIVE, MANIFEST, BackupError, checksum
from ops import backup_remote as remote


class BucketFixture:
    """Synthetic object storage implementing the S3 operations used by the runner."""

    def __init__(self):
        self.objects = {}
        self.corrupt_download = False

    def put_object(self, *, Bucket, Key, Body, Metadata=None, **_kwargs):
        self.objects[Key] = (Body, Metadata or {})

    def upload_file(self, filename, bucket, key, ExtraArgs):
        self.put_object(Bucket=bucket, Key=key, Body=Path(filename).read_bytes(),
                        Metadata=ExtraArgs["Metadata"])

    def head_object(self, *, Bucket, Key):
        body, metadata = self.objects[Key]
        return {"ContentLength": len(body), "Metadata": metadata}

    def get_object(self, *, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key][0])}

    def download_file(self, bucket, key, filename):
        body = self.objects[key][0]
        if self.corrupt_download:
            body = bytes((body[0] ^ 1,)) + body[1:]
        Path(filename).write_bytes(body)

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, *, Bucket, Prefix):
        return [{"Contents": [{"Key": key} for key in self.objects if key.startswith(Prefix)]}]


def local_backup(directory: Path) -> Path:
    now = datetime.now(UTC)
    point = directory / f"balagh-{now:%Y%m%dT%H%M%SZ}-12345678"
    point.mkdir()
    archive = point / ARCHIVE
    archive.write_bytes(b"Synthetic custom archive")
    (point / MANIFEST).write_text(json.dumps({
        "restore_point_utc": now.isoformat(),
        "completed_utc": now.isoformat(),
        "revision": "0029",
        "size": archive.stat().st_size,
        "sha256": checksum(archive),
    }), encoding="utf-8")
    return point


def test_publish_marker_requires_successful_download_verification(tmp_path, monkeypatch):
    backup = local_backup(tmp_path)
    client = BucketFixture()
    # Real encryption/decryption is covered by the optional encrypted PostgreSQL rehearsal.
    monkeypatch.setattr(remote, "encrypt_backup",
                        lambda _backup, output, _recipient: output.write_bytes(b"Synthetic encrypted bytes"))
    client.corrupt_download = True
    with pytest.raises(BackupError, match="integrity check"):
        remote.publish_backup(client, "fixture", backup, "fixture-recipient")
    assert not any(key.endswith(remote.MARKER_SUFFIX) for key in client.objects)
    with pytest.raises(BackupError, match="No verified remote"):
        remote.select_point(client, "fixture")
    client.corrupt_download = False
    point = remote.publish_backup(client, "fixture", backup, "fixture-recipient")
    assert point.marker_key in client.objects
    assert remote.check_remote(client, "fixture") == point


def test_verified_remote_point_rejects_stale_or_corrupt_bytes(tmp_path, monkeypatch):
    backup = local_backup(tmp_path)
    client = BucketFixture()
    monkeypatch.setattr(remote, "encrypt_backup",
                        lambda _backup, output, _recipient: output.write_bytes(b"Synthetic encrypted bytes"))
    point = remote.publish_backup(client, "fixture", backup, "fixture-recipient")
    # An interrupted later upload without a completion marker must not hide the usable point.
    client.put_object(Bucket="fixture", Key="balagh/balagh-20991231T000000Z-00000000.tar.age", Body=b"partial")
    assert remote.check_remote(client, "fixture", now=point.restore_point + timedelta(hours=23)) == point
    with pytest.raises(BackupError, match="older than 24 hours"):
        remote.check_remote(client, "fixture", now=point.restore_point + timedelta(hours=25))
    client.corrupt_download = True
    with pytest.raises(BackupError, match="integrity check"):
        remote.check_remote(client, "fixture")


def test_schedule_does_not_signal_success_after_failed_publication(monkeypatch, tmp_path):
    signal = Mock(return_value=True)
    monkeypatch.setattr(remote, "send_signal", signal)
    monkeypatch.setattr(remote, "export_backup", lambda directory, **_kwargs: local_backup(directory))
    monkeypatch.setattr(remote, "publish_backup", Mock(side_effect=BackupError("readback failed")))
    with pytest.raises(BackupError, match="readback failed"):
        remote.scheduled_backup(BucketFixture(), "fixture", "recipient", "https://heartbeat.example/check")
    assert [call.args[1] if len(call.args) > 1 else "" for call in signal.call_args_list] == ["start", "fail"]


def test_package_extraction_rejects_unexpected_paths(tmp_path):
    bundle = tmp_path / "test.tar"
    with tarfile.open(bundle, "w") as archive:
        member = tarfile.TarInfo("../outside.txt")
        data = b"not allowed"
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
    directory = tmp_path / "output"
    directory.mkdir()
    with pytest.raises(BackupError, match="unexpected files"):
        remote.extract_backup(bundle, directory)
    assert not (tmp_path / "outside.txt").exists()


def test_container_client_requires_explicit_tls_target_and_forwards_secret_names(monkeypatch):
    monkeypatch.delenv("PGSERVICE", raising=False)
    for name, value in {
        "PGHOST": "fixture.pooler.example", "PGUSER": "backup-user", "PGDATABASE": "fixture",
        "PGPASSWORD": "synthetic-secret", "PGSSLMODE": "disable",
    }.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(BackupError, match="PGSSLMODE"):
        remote.postgres_client_prefix("postgres:17")
    monkeypatch.setenv("PGSSLMODE", "require")
    prefix = remote.postgres_client_prefix("postgres:17")
    assert "PGPASSWORD" in prefix and "synthetic-secret" not in prefix
    assert prefix[-1] == "postgres:17"
    assert "--rm" in prefix and "--pull" in prefix

