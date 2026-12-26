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
