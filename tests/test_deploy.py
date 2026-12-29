from pathlib import Path
import re
import secrets
import ssl
from unittest.mock import MagicMock
import pytest
import yaml
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from deploy import runtime

ROOT=Path(__file__).resolve().parents[1]
DEPLOY=ROOT/"deploy"


def test_release_revision_and_routine_coverage():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    assert ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()==runtime.REVISION
    backup=yaml.safe_load((DEPLOY/"compose.yaml").read_text())["services"]["backup"]["entrypoint"]
    assert "--routines" not in backup and "--skip-triggers" in backup
    grants=(DEPLOY/"grants.sql.in").read_text()
    sql=runtime.routine_sql()
    assert sql.count("DEFINER='tf_migrator'@'%' PROCEDURE")==10
    for name in re.findall(r"PROCEDURE (\w+)",sql):
        assert f"EXECUTE ON PROCEDURE teamfund.{name} TO 'tf_web'" in grants
    assert "ON *.*" not in grants and "TRIGGER" not in grants
    drill=(DEPLOY/"restore-drill.sh").read_text()
    assert "== "+runtime.REVISION+" ]]" in drill
    assert "history_read" in drill and "overview_champions" in drill


@pytest.mark.skipif(runtime.os.name!="nt",reason="Windows DPAPI")
def test_offline_rewrap(tmp_path):
    from tools.local_backup import protect
    from tools.evidence_migration import rewrap
    from app.modules.operations.archive import digest
    from cryptography.fernet import InvalidToken
    data=secrets.token_bytes(256)
    original=protect(data)
    source=tmp_path/digest(b"7:"+data)
    source.write_bytes(original)
    target=tmp_path/"encrypted"
    target.mkdir()
    key=Fernet.generate_key()
    with pytest.raises(ValueError):
        rewrap(source,target,8,key)
    rewrap(source,target,7,key)
    with pytest.raises(FileExistsError):
        rewrap(source,target,7,key)
    token=(target/source.name).read_bytes()
    assert source.read_bytes()==original and Fernet(key).decrypt(token)==data
    with pytest.raises(InvalidToken):
        Fernet(Fernet.generate_key()).decrypt(token)


def test_compose_isolation():
    spec=yaml.safe_load((DEPLOY/"compose.yaml").read_text())
    services=spec["services"]
    assert spec["networks"]["database"]["internal"]
    assert services["nginx"]["ports"]==["127.0.0.1:443:8443"]
    assert services["mysql"]["networks"]==["database"]
    assert services["scheduler"]["profiles"]==["jobs"]
    assert services["scheduler"]["image"]==services["web"]["image"]
    for role,service in services.items():
        if role!="nginx":
            assert not service.get("ports")
        if role in ("mysql","nginx","backup"):
            assert re.search(r"@sha256:[0-9a-f]{64}$",service["image"])
        else:
            assert service["read_only"] and service["cap_drop"]==["ALL"]
        for entry in service["secrets"]:
            name=entry if isinstance(entry,str) else entry["source"]
            assert name in spec["secrets"]
            assert name!="mysql_root" or role=="mysql"
    assert runtime.PATCH in services["mysql"]["image"]
    assert "require_secure_transport=ON" in (DEPLOY/"mysql.cnf").read_text()
    nginx=(DEPLOY/"nginx.conf").read_text()
    assert "TLSv1.2 TLSv1.3" in nginx and "X-Forwarded-For $remote_addr;" in nginx
    assert all(re.fullmatch(r"[\w.\[\]-]+==[\w.]+( --hash=sha256:[0-9a-f]{64})+",r)
               for r in (DEPLOY/"linux.lock").read_text().splitlines())


def test_production_http(monkeypatch):
    monkeypatch.setenv("PUBLIC_HOST","app.example.org")
    monkeypatch.setenv("BREVO_ENABLED","false")
    monkeypatch.setenv("TEAMFUND_MAIL","disabled")
    monkeypatch.setattr(runtime,"secret",lambda key:secrets.token_hex(48) if key=="session_key" else Fernet.generate_key().decode())
    engine=MagicMock()
    schema=engine.connect.return_value.__enter__.return_value.exec_driver_sql.return_value
    schema.scalar_one.side_effect=[runtime.REVISION,1,"0004"]
    app=runtime.web(engine)
    assert not any(r.path.startswith("/api/v1/sandbox") for r in app.routes if hasattr(r,"path"))
    with TestClient(app,base_url="https://app.example.org") as c:
        assert c.get("/").status_code==200
        assert c.get("/docs").status_code==404
        assert c.post("/api/v1/sandbox/verify").status_code==404
        assert c.get("/health",headers={"host":"other.example.org"}).status_code==400
        assert c.get("/ready").status_code==200
        assert c.get("/ready").status_code==503


@pytest.mark.parametrize("key",["LOCAL_TLS_EXCEPTION","LIVE_LENDING_ENABLED","LIVE_PAYMENTS_ENABLED","DATABASE_URL","DB_HOST"])
def test_production_rejects_local_settings(monkeypatch,key):
    monkeypatch.setenv("APP_ENV","production")
    monkeypatch.setenv(key,"true")
    with pytest.raises(RuntimeError):
        runtime.guard()


def test_production_secret_recovery(tmp_path,monkeypatch):
    from app.modules.identity.web import COOKIE
    assert COOKIE==dict(secure=True,httponly=True,samesite="strict",path="/")
    monkeypatch.setattr(runtime,"SECRETS",tmp_path)
    monkeypatch.setenv("PUBLIC_HOST","app.example.org")
    monkeypatch.setenv("BREVO_ENABLED","true")
    monkeypatch.setenv("TEAMFUND_MAIL","disabled")
    monkeypatch.delenv("BREVO_FROM",raising=False)
    with pytest.raises(RuntimeError):
        runtime.configure_mail()
    monkeypatch.setenv("BREVO_FROM","sender@example.org")
    for name,value in (("session_key",secrets.token_hex(48)),("archive_key",Fernet.generate_key().decode()),
                       ("brevo_api_key",secrets.token_hex(32))):
        (tmp_path/name).write_text(value)
    first,second=MagicMock(),MagicMock()
    key=runtime.web(first).state.security.key
    token=first.archive_cipher.encrypt(b"fixture")
    assert runtime.web(second).state.security.key==key
    assert second.archive_cipher.decrypt(token)==b"fixture"
    assert runtime.os.environ["TEAMFUND_MAIL"]=="brevo"


def test_duplicate_worker_refused(monkeypatch):
    monkeypatch.setenv("SCHEDULE_ENABLED","true")
    monkeypatch.setenv("BREVO_ENABLED","true")
    monkeypatch.setattr(runtime,"configure_mail",lambda:None)
    engine=MagicMock()
    lease=engine.connect.return_value.__enter__.return_value
    lease.exec_driver_sql.return_value.scalar_one.side_effect=[runtime.REVISION,0]
    blocking=MagicMock()
    monkeypatch.setitem(runtime.sys.modules,"apscheduler.schedulers.blocking",blocking)
    start=blocking.BlockingScheduler.return_value.start
    with pytest.raises(RuntimeError):
        runtime.worker(engine)
    start.assert_not_called()


def test_private_evidence_mount(monkeypatch):
    from app.modules.operations import history_evidence as evidence
    db=MagicMock()
    engine=db.get_bind.return_value
    engine.dialect.name="mysql"
    engine.url.database="teamfund"
    root=engine.history_evidence
    root.resolve.return_value=root
    info=root.stat.return_value
    info.st_uid=10001
    info.st_mode=0o700
    linux=MagicMock()
    linux.name="posix"
    linux.getuid.return_value=10001
    monkeypatch.setattr(evidence,"os",linux)
    assert evidence.directory(db) is root
    info.st_mode=0o750
    with pytest.raises(evidence.Denied):
        evidence.directory(db)
    info.st_mode=0o700
    engine.archive_cipher=None
    with pytest.raises(evidence.Denied):
        evidence.directory(db)


def test_tls_and_version(monkeypatch):
    monkeypatch.setattr(ssl.SSLContext,"load_verify_locations",lambda *a,**kw:None)
    ctx=runtime.tls()
    assert ctx.check_hostname and not ctx.hostname_checks_common_name and ctx.verify_mode==ssl.CERT_REQUIRED
    conn=MagicMock()
    cursor=conn.cursor.return_value.__enter__.return_value
    for version in (runtime.PATCH,"8.0.32","8.4.13"):
        cursor.fetchone.side_effect=[("tf_web@%","teamfund",3306,"NONE","STRICT_TRANS_TABLES","+00:00",version,1),("Ssl_version","TLSv1.3")]
        if version==runtime.PATCH:
            runtime.verify(conn,"tf_web")
        else:
            with pytest.raises(RuntimeError):
                runtime.verify(conn,"tf_web")
