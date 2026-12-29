"""Synthetic stream tests only. No account data or server access."""
from io import BytesIO

from cryptography.exceptions import InvalidTag
import pytest

from tools import local_backup as backup


def test_backup_integrity_and_truncation(monkeypatch, tmp_path):
    # Isolate the authenticated stream format from Windows-specific key wrapping.
    monkeypatch.setattr(backup, "protect", lambda value, decrypt=False: value)
    path = tmp_path / "fixture.tfbackup"
    data = (b"USE `mysql`;CREATE TABLE `db`;INSERT INTO `user` "
            + b"synthetic-fixture" * 80000 + b"\n-- Dump completed on test")
    with path.open("wb") as f:
        digest = backup.seal(BytesIO(data), f)
    assert backup.verify(path) == digest
    encrypted = path.read_bytes()
    assert b"synthetic-fixture" not in encrypted
    path.write_bytes(encrypted[:-5])
    with pytest.raises(InvalidTag):
        backup.verify(path)
    path.write_bytes(encrypted[:100] + bytes([encrypted[100] ^ 1]) + encrypted[101:])
    with pytest.raises(InvalidTag):
        backup.verify(path)


def test_incomplete_dump_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(backup, "protect", lambda value, decrypt=False: value)
    path = tmp_path / "missing.partial"
    with path.open("wb") as f:
        backup.seal(BytesIO(b"unfinished"), f)
    with pytest.raises(ValueError, match="Missing account state"):
        backup.verify(path)


@pytest.mark.parametrize("missing", [None, "teamfund_test", "audit_events", "journal_lines"])
def test_scoped_backup(monkeypatch, tmp_path, missing):
    monkeypatch.setattr(backup, "protect", lambda value, decrypt=False: value)
    path = tmp_path / "teamfund-mysql80-fixture.tfbackup"
    sql = b"USE `teamfund_dev`; USE `teamfund_test`; CREATE TABLE `users`; CREATE TABLE `audit_events`; CREATE TABLE `journals`; CREATE TABLE `journal_lines`;\n-- Dump completed on test"
    if missing:
        sql = sql.replace(missing.encode(), b"missing")
    with path.open("wb") as stream:
        digest = backup.seal(BytesIO(sql), stream)
    if missing:
        with pytest.raises(ValueError):
            backup.verify(path, teamfund=True)
    else:
        assert backup.verify(path, teamfund=True) == digest
