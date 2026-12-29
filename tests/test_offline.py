from datetime import UTC, datetime, timedelta, timezone
from io import StringIO
import ssl
from unittest.mock import MagicMock

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.core import config
from app.core.config import Settings
from app.db import engine
from app.db.base import UTCInstant
from app.db.metadata import metadata
from app.main import create_app


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for field in Settings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
    monkeypatch.setattr("pymysql.connections.Connection.connect",
                        lambda *a, **kw: pytest.fail("Unexpected MySQL connection"))


def configured(**kwargs):
    return Settings(**(dict(app_env="development", db_enabled=True, synthetic_data_only=True,
                            db_host="127.0.0.1", db_port=3307, db_user="teamfund_app",
                            db_name="teamfund_dev", db_password="dummy-only") | kwargs))


def test_http():
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").status_code == 503
        assert "SwaggerUIBundle" in client.get("/docs").text
        assert set(client.get("/openapi.json").json()["paths"]) == {"/health", "/ready"}
        assert client.post("/health").status_code == 405


def test_no_production_docs():
    with TestClient(create_app(Settings(app_env="production"))) as client:
        assert client.get("/docs").status_code == 404


def test_readiness_redaction_and_recovery():
    app = create_app()
    with TestClient(app) as client:
        fake = app.state.engine = MagicMock()
        fake.connect.side_effect = RuntimeError("sensitive")
        response = client.get("/ready")
        assert response.status_code == 503 and "sensitive" not in response.text
        fake.connect.side_effect = None
        fake.connect.return_value.__enter__.return_value.exec_driver_sql.return_value.scalar_one.return_value = 1
        assert client.get("/ready").status_code == 200


@pytest.mark.parametrize("changes", [
    {"app_env": env, "local_tls_exception": True}
    for env in ("production", "ci", "staging", "remote", "other")
] + [{"db_port": 3306}, {"db_host": "localhost"}, {"db_host": "0.0.0.0"},
     {"synthetic_data_only": False}, {"db_password": ""}, {"live_payments_enabled": True},
     {"live_lending_enabled": True}, {"db_name": "teamfund_test"},
     {"db_user": "teamfund_migrator"}, {"db_user": "root"}])
def test_refuse_unsafe_settings(changes):
    with pytest.raises(ValueError) as exc:
        create_app(configured(**changes))
    assert "dummy-only" not in str(exc.value)


@pytest.mark.parametrize("env,role", config.TARGETS)
def test_accounts(env, role):
    schema, user = config.TARGETS[env, role]
    settings = configured(app_env=env, db_user=user, db_name=schema)
    settings.require_target(role)
    with pytest.raises(ValueError):
        settings.require_target("web" if role == "migration" else "migration")
    assert "dummy-only" not in repr(settings)


def test_disabled_and_ci(monkeypatch):
    with pytest.raises(ValueError):
        engine.build_engine(Settings())
    monkeypatch.setenv("CI", "true")
    with pytest.raises(ValueError):
        configured(local_tls_exception=True)


@pytest.mark.parametrize("exception", [True, False])
def test_tls_policy(monkeypatch, exception):
    # No network or machine-specific CA required for this policy unit test.
    monkeypatch.setattr(config, "local_workstation", lambda: True)
    monkeypatch.setattr(engine.LocalTLS, "load_verify_locations", lambda *a, **kw: None)
    monkeypatch.setattr(engine, "CA_PATH", MagicMock())
    monkeypatch.setattr(ssl, "PEM_cert_to_DER_cert", lambda _: b"dummy")
    monkeypatch.setattr(engine, "CA_SHA256", engine.hashlib.sha256(b"dummy").hexdigest())
    engine.CA_PATH.read_text.return_value = "-----BEGIN CERTIFICATE-----"
    if exception:
        with pytest.raises(ValueError):
            configured(local_tls_exception=True)
        return
    settings = configured()
    ctx = engine.tls_context(settings)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname == (not exception)
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
    db = engine.build_engine(settings)
    assert "dummy-only" not in str(db.url)
    db.dispose()


def test_wrong_ca(tmp_path, monkeypatch):
    path = tmp_path / "bad.pem"
    path.write_text(ssl.DER_cert_to_PEM_cert(b"other"))
    monkeypatch.setattr(engine, "CA_PATH", path)
    with pytest.raises(ssl.SSLCertVerificationError):
        engine.build_engine(configured())


@pytest.mark.parametrize("addr", [("127.0.0.1", 3307), ("192.0.2.1", 3307)])
def test_reject_peer_before_auth(monkeypatch, addr):
    peer = MagicMock()
    peer.getpeername.return_value = addr
    peer.getpeercert.return_value = b"changed"
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", lambda *a, **kw: peer)
    with pytest.raises(ssl.SSLCertVerificationError):
        engine.LocalTLS(ssl.PROTOCOL_TLS_CLIENT).wrap_socket(None)
    peer.close.assert_called_once()


def test_session():
    db = MagicMock()
    cursor = db.cursor.return_value.__enter__.return_value
    row = ("teamfund_app@127.0.0.1", "teamfund_dev", 3307, "NONE",
           "STRICT_TRANS_TABLES", "+00:00", "8.4.13")
    cursor.fetchone.side_effect = [row, ("Ssl_cipher", "TLS_AES_256_GCM_SHA384")]
    engine.check_session(db, configured())
    for index, value in enumerate(("root@localhost", "teamfund_test", 3306, "admin", "", "SYSTEM", "8.0.31")):
        cursor.fetchone.side_effect = [row[:index] + (value,) + row[index+1:]]
        with pytest.raises(RuntimeError):
            engine.check_session(db, configured())


def test_utc():
    typ = UTCInstant()
    with pytest.raises(ValueError):
        typ.process_bind_param(datetime(2026, 1, 1), None)
    instant = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    raw = typ.process_bind_param(instant, None)
    assert raw == datetime(2025, 12, 31, 18, 30)
    assert typ.process_result_value(raw, None).tzinfo == UTC


def test_revision_sql():
    buf = StringIO()
    cfg = Config("alembic.ini", output_buffer=buf)
    command.upgrade(cfg, "0001", sql=True)
    ddl = buf.getvalue()
    baseline = {"users", "admin_slots", "admin_grants", "settings", "audit_events"}
    assert ddl.count("ENGINE=InnoDB") == len(baseline) == 5
    assert baseline <= metadata.tables.keys()
    for table in metadata.sorted_tables:
        if table.name not in baseline:
            continue
        segment = ddl.split(f"CREATE TABLE {table.name} (")[1].split(";")[0]
        for column in table.columns:
            assert f"    {column.name} " in segment
        for constraint in table.constraints:
            if constraint.name=="ck_admin_slots_eight_slots":
                assert "ck_admin_slots_two_slots" in segment
                latest=StringIO()
                command.upgrade(Config("alembic.ini",output_buffer=latest),"0008:0009",sql=True)
                assert constraint.name in latest.getvalue() and "slot BETWEEN 1 AND 8" in latest.getvalue()
                assert "WHERE slot=8" in latest.getvalue() and "CASCADED CHECK OPTION" in latest.getvalue()
            else:
                assert constraint.name in segment
    assert "CHECK (slot IN (1, 2))" in ddl
    assert "DATETIME(6)" in ddl
    assert "password_hash" in ddl
    command.downgrade(cfg, "0001:base", sql=True)
    drops = buf.getvalue()[len(ddl):]
    assert drops.index("DROP TABLE admin_grants") < drops.index("DROP TABLE admin_slots") < drops.index("DROP TABLE users")
