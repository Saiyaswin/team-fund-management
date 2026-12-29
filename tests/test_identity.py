"""Exercise real HTTP handlers, Argon2id and JWTs on isolated synthetic accounts."""
from datetime import timedelta
import secrets

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool

from app.db.engine import transaction
from app.db.metadata import metadata
from app.main import create_app
from app.modules.identity import service
from app.modules.identity.auth_models import Token
from app.modules.identity.models import User
from app.modules.identity.security import now, password_ok
from app.modules.identity.web import REFRESH, ACCESS


@compiles(BIGINT, "sqlite")
@compiles(TINYINT, "sqlite")
def as_integer(type_, compiler, **kwargs):
    return "INTEGER"


@pytest.fixture
def api():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def setup(conn, _):
        conn.create_collation("ascii_bin", lambda a,b: (a>b)-(a<b))
        conn.execute("PRAGMA foreign_keys=ON")
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE VIEW second_primary AS SELECT * FROM admin_slots WHERE slot=8")
        conn.exec_driver_sql("CREATE TRIGGER add_primary INSTEAD OF INSERT ON second_primary "
                             "BEGIN SELECT CASE WHEN NEW.slot!=8 THEN RAISE(ABORT,'seat') END; "
                             "INSERT INTO admin_slots(slot,user_id,appointed_by,appointed_at) "
                             "VALUES(NEW.slot,NEW.user_id,NEW.appointed_by,NEW.appointed_at); END")
        conn.exec_driver_sql("CREATE VIEW secondary_slots AS SELECT * FROM admin_slots WHERE slot BETWEEN 2 AND 7 AND appointed_by IS NOT NULL")
        conn.exec_driver_sql("CREATE TRIGGER add_secondary INSTEAD OF INSERT ON secondary_slots "
                             "BEGIN SELECT CASE WHEN NEW.slot NOT BETWEEN 2 AND 7 OR NEW.appointed_by IS NULL THEN RAISE(ABORT,'seat') END; INSERT INTO admin_slots(slot,user_id,appointed_by,appointed_at) "
                             "VALUES(NEW.slot,NEW.user_id,NEW.appointed_by,NEW.appointed_at); END")
        conn.exec_driver_sql("CREATE TRIGGER del_secondary INSTEAD OF DELETE ON secondary_slots "
                             "BEGIN DELETE FROM admin_slots WHERE id=OLD.id AND slot BETWEEN 2 AND 7; END")
    app = create_app()
    app.state.engine = engine
    app.state.mail = []
    app.state.send_mail = lambda *msg: app.state.mail.append(msg)
    yield app
    engine.dispose()


def client(api):
    return TestClient(api, base_url="https://testserver", follow_redirects=False)


def post(c, action, data=None):
    csrf = c.cookies.get("__Host-csrf")
    if not csrf:
        c.get("/login")
        csrf = c.cookies["__Host-csrf"]
    route = action if action.startswith("admin/") else "auth/" + action
    if data is None and action.split("/")[-1].startswith(("grant_","remove_","appoint_primary")):
        data=dict(confirmed_change=True,reauth=getattr(c,"test_key",""))
    return c.post("/api/v1/" + route, json=data or {}, headers={"X-CSRF-Token":csrf})


def identity(index):
    password = secrets.token_urlsafe(22)
    return dict(first="Test", last="Person", email=f"person{index}@example.test",
                mobile=f"900000{index:04d}", password=password, confirm_password=password,
                age="24", address="Synthetic address")


def login(c, data):
    c.test_key=data["password"]
    result=post(c,"login", {k:data[k] for k in ("email","password")})
    if result.status_code==200 and result.json().get("next")=="/workspace":
        assert c.post("/api/v1/workspace",json={"mode":"admin"},
                      headers={"X-CSRF-Token":c.cookies["__Host-csrf"]}).status_code==200
    return result


def verified(api, c, data):
    assert post(c,"register",data).status_code == 202
    code = api.state.mail[-1][2]
    assert post(c,"verify",dict(email=data["email"],token=code)).status_code == 200
    assert post(c,"verify",dict(email=data["email"],token=code)).status_code == 400
    with transaction(api.state.engine) as db:
        user = db.scalar(select(User).where(User.email == data["email"]))
        assert user.state == service.PENDING
        assert user.password_hash.startswith("$argon2id$") and password_ok(user.password_hash,data["password"])
        return user.id


def primary(api):
    c, data = client(api), identity(1)
    verified(api,c,data)
    with transaction(api.state.engine) as db:
        service.bootstrap(db,data["email"],data["password"])
    assert login(c,data).status_code == 200
    return c


@pytest.mark.parametrize("page", ["/","/login","/register","/verify","/forgot","/reset","/pending"])
def test_pages(api,page):
    c = client(api)
    r = c.get(page)
    assert r.status_code == 200 and "TeamFund" in r.text
    assert "no-store" in r.headers["cache-control"]
    if page == "/register":
        assert all(f'name="{k}"' in r.text for k in identity(3))
        assert "/api/v1/auth/register" in r.text


def test_invalid_and_private(api):
    c, data = client(api), identity(5)
    assert c.get("/admin").status_code == 303
    assert c.get("/api/v1/me").status_code == 401
    assert c.post("/api/v1/auth/register",json=data).status_code == 403
    for extra in ({"age":-1},{"email":"wrong"},{"first":""},{"mobile":"x"},
                  {"role":"primary"},{"confirm_password":"mismatch"}):
        r = post(c,"register",data | extra)
        assert r.status_code == 422 and data["password"] not in r.text
    assert not api.state.mail


def test_duplicate_pending_and_expiry(api,monkeypatch):
    c, data = client(api), identity(9)
    assert post(c,"register",data).json() == post(c,"register",data).json()
    assert post(c,"register",data | {"email":"other@example.test"}).status_code == 202
    assert len(api.state.mail) == 1
    assert login(c,data).status_code == 401
    code = api.state.mail[0][2]
    with transaction(api.state.engine) as db:
        row = db.scalar(select(Token))
        assert code != row.digest
        row.expires_at = now()-timedelta(minutes=1)
    assert post(c,"verify",dict(email=data["email"],token=code)).status_code == 400
    start=now()
    for step in range(3):
        monkeypatch.setattr(service,"now",lambda: start+timedelta(seconds=61*step))
        assert post(c,"resend",dict(email=data["email"])).status_code == 202
    assert post(c,"resend",dict(email=data["email"])).status_code == 429
    assert post(c,"verify",dict(email=data["email"],token=api.state.mail[-2][2])).status_code == 400
    assert post(c,"verify",dict(email=data["email"],token=api.state.mail[-1][2])).status_code == 200
    assert login(c,data).json()["next"] == "/pending"
    assert c.get("/api/v1/me").status_code == 401


def test_session_rotation_reset_logout(api):
    p = primary(api)
    c, data = client(api), identity(2)
    uid = verified(api,c,data)
    assert post(p,f"admin/{uid}/approve").status_code == 200
    r = login(c,data)
    assert "HttpOnly" in r.headers["set-cookie"] and "Secure" in r.headers["set-cookie"]
    assert c.get("/member").status_code == 200
    assert c.get("/admin").status_code == 403
    old = dict(c.cookies)
    assert post(c,"refresh").status_code == 200
    replay = client(api)
    replay.cookies.update(old)
    assert post(replay,"refresh").status_code == 401
    assert replay.get("/api/v1/me").status_code == 401
    assert post(c,"forgot",{"email":data["email"]}).status_code == 202
    new = identity(2)
    payload = dict(password=new["password"],confirm_password=new["password"],token=api.state.mail[-1][2])
    assert post(client(api),"reset",payload).status_code == 200
    assert post(client(api),"reset",payload).status_code == 400
    assert c.get("/api/v1/me").status_code == 401
    assert login(c,data).status_code == 401
    assert login(c,new).status_code == 200
    assert post(c,"logout").status_code == 200
    assert not c.cookies.get(ACCESS) and not c.cookies.get(REFRESH)


def test_seven_administrators(api):
    from app.modules.audit.models import AuditEvent
    from test_workspace import write
    p=primary(api)
    c=client(api)
    data=identity(7)
    last=verified(api,c,data)
    assert post(p,f"admin/{last}/approve").status_code==200
    with transaction(api.state.engine) as db:
        at=now()
        people=[User(first="Synthetic",last=f"Member {i}",email=f"seat{i}@example.test",
                     mobile=f"880000000{i}",state="ACTIVE",verified_at=at,decided_at=at,
                     password_hash="disabled",created_at=at) for i in range(6)]
        db.add_all(people)
    for person in people[:5]:
        assert post(p,f"admin/{person.id}/appoint").status_code==200
    assert post(p,f"admin/{last}/appoint").status_code==200
    assert post(p,f"admin/{people[-1].id}/appoint").status_code==409
    assert login(c,data).status_code==200
    page=c.get("/admin").text
    assert "7 of 8 occupied" in page and "Remove Administrator Role" not in page
    assert p.get("/admin").text.count("Remove Administrator Role")==6
    for action in ("appoint","revoke","suspend","grant_suspend"):
        assert post(c,"admin/1/"+action).status_code==403
    assert post(c,f"admin/{people[0].id}/revoke").status_code==403
    assert write(c,"sandbox/loan_rate",percent="6").status_code==403
    assert write(c,"sandbox/upi/configure",name="Test Fund",vpa="fund@example").status_code==403
    assert "Verify synthetic receipt" in c.get("/teampay").text
    assert post(p,f"admin/{last}/revoke").status_code==200
    assert c.get("/api/v1/me").status_code==401
    assert login(c,data).status_code==200 and c.get("/admin").status_code==403
    assert "6 of 8 occupied" in p.get("/admin").text
    assert post(p,f"admin/{people[-1].id}/appoint").status_code==200
    with transaction(api.state.engine) as db:
        assert db.get(User,last).state=="ACTIVE"
        assert list(db.scalars(select(AuditEvent.action).where(AuditEvent.entity_id==last,
            AuditEvent.actor==1,AuditEvent.action.in_(("appoint","revoke"))).order_by(AuditEvent.id)))==["appoint","revoke"]


def test_secondary_and_suspension(api):
    p = primary(api)
    c, data = client(api), identity(2)
    uid = verified(api,c,data)
    assert post(p,f"admin/{uid}/approve").status_code == 200
    assert login(c,data).status_code == 200
    assert post(p,f"admin/{uid}/appoint").status_code == 200
    assert c.get("/api/v1/me").status_code == 401
    assert login(c,data).status_code == 200
    assert c.get("/admin").status_code == 200
    assert p.get("/admin").status_code == 200
    m, other = client(api), identity(3)
    mid = verified(api,m,other)
    assert post(c,f"admin/{mid}/approve").status_code == 200
    assert post(c,f"admin/{mid}/appoint").status_code == 403
    assert post(p,f"admin/{mid}/appoint").status_code == 200
    assert post(p,f"admin/{mid}/revoke").status_code == 200
    assert post(c,f"admin/{mid}/suspend").status_code == 403
    assert post(p,f"admin/{uid}/grant_suspend").status_code == 200
    login(c,data)
    assert login(m,other).status_code == 200
    assert post(c,"admin/1/suspend").status_code == 403
    assert post(c,f"admin/{mid}/suspend").status_code == 200
    assert m.get("/api/v1/me").status_code == 401
    assert login(m,other).status_code == 401
    assert post(p,f"admin/{mid}/restore").status_code == 200
    assert post(p,f"admin/{uid}/revoke").status_code == 200
    assert c.get("/api/v1/me").status_code == 401
    assert login(c,data).status_code == 200 and c.get("/admin").status_code == 403
    denied = identity(4)
    rid = verified(api,m,denied)
    assert post(p,f"admin/{rid}/reject").status_code == 200
    assert login(m,denied).status_code == 401
    with transaction(api.state.engine) as db, pytest.raises(service.Denied):
        service.bootstrap(db,other["email"],other["password"])


def test_rate_limit_and_no_account_enumeration(api):
    c = client(api)
    data = identity(11)
    assert post(c,"register",data).status_code == 202
    unknown = identity(12)
    assert login(c, unknown).json()["message"] == login(c, data).json()["message"]
    for _ in range(6):
        assert login(c, unknown).status_code == 401
    assert login(c, unknown).status_code == 429
    assert post(c,"forgot",{"email":unknown["email"]}).json() == post(
        c, "forgot", {"email":data["email"]}).json()


def test_signed_cookies_and_origin(api):
    c = primary(api)
    assert c.post("/api/v1/auth/logout", json={}, headers={
        "Origin":"https://outside.example.test", "X-CSRF-Token":c.cookies["__Host-csrf"]
    }).status_code == 403
    assert c.get("/api/v1/me").status_code == 200
    for invalid in (c.cookies[REFRESH], c.cookies[ACCESS] + "invalid"):
        forged = client(api)
        forged.cookies.set(ACCESS, invalid)
        assert forged.get("/api/v1/me").status_code == 401
    assert post(c,"logout").status_code == 200


def test_brevo_adapter_isolated(monkeypatch):
    import json
    from unittest.mock import MagicMock
    from app.modules.identity import mail
    client=MagicMock()
    reply=client.return_value.getresponse.return_value
    reply.status=201
    reply.read.return_value=b'{"messageId":"<fixture@relay.test>"}'
    monkeypatch.setenv("TEAMFUND_MAIL","brevo")
    monkeypatch.setattr(mail,"credentials",lambda:("sender@example.test",secrets.token_urlsafe()))
    monkeypatch.setattr(mail,"HTTPSConnection",client)
    audit=MagicMock()
    monkeypatch.setattr(mail,"record",audit)
    mail.deliver("fixture@example.test","reset",secrets.token_urlsafe(),now())
    audit.assert_called_once_with(201,"accepted","<fixture@relay.test>")
    request=client.return_value.request.call_args
    assert request.args==("POST","/v3/smtp/email")
    body=json.loads(request.kwargs["body"])
    assert body["sender"]==dict(name="TeamFund",email="sender@example.test")
    assert body["to"]==[dict(email="fixture@example.test")]


def test_auth_revision():
    from alembic import command
    from alembic.config import Config
    from io import StringIO
    output = StringIO()
    cfg = Config("alembic.ini", output_buffer=output)
    command.upgrade(cfg, "0001:head", sql=True)
    sql = output.getvalue()
    for name in ("profiles", "sessions", "tokens"):
        assert f"CREATE TABLE {name}" in sql
    assert "WITH CASCADED CHECK OPTION" in sql
    command.downgrade(cfg, "0002:0001", sql=True)
    assert "DROP VIEW secondary_slots" in output.getvalue()


def test_dual_primary(api):
    from test_workspace import write
    from app.modules.audit.models import AuditEvent
    p=primary(api)
    q,r=client(api),client(api)
    b,d=identity(2),identity(3)
    uid=verified(api,q,b)
    other=verified(api,r,d)
    promote=f"admin/{uid}/appoint_primary"
    assert post(p,promote).status_code==409
    for target in (uid,other):
        assert post(p,f"admin/{target}/approve").status_code==200
    assert login(q,b).status_code==200
    assert post(p,promote,{}).status_code==403
    assert post(p,promote,dict(confirmed_change=True,reauth="wrong")).status_code==403
    assert post(p,promote,dict(confirmed_change=False,reauth=p.test_key)).status_code==403
    assert post(p,promote).status_code==200
    assert q.get("/api/v1/me").status_code==401
    assert login(q,b).status_code==200
    assert post(p,f"admin/{other}/appoint_primary").status_code==409
    for user,target in ((p,uid),(q,1)):
        page=user.get("/admin").text
        assert "2 of 2 occupied" in page and "0 of 6 occupied" in page
        assert "Appoint Second Primary" not in page
        for action in ("revoke","suspend","grant_suspend","remove_finance"):
            assert post(user,f"admin/{target}/{action}").status_code==403
        assert user.get("/contributions").status_code==200
        assert user.get("/ledger").status_code==200
    assert write(q,"sandbox/loan_rate",percent="7",reauth="wrong").status_code==403
    assert write(q,"sandbox/loan_rate",percent="7").status_code==200
    assert write(q,"sandbox/upi/configure",name="Test Fund",vpa="fund@example").status_code==200
    assert post(q,f"admin/{other}/appoint").status_code==200
    assert login(r,d).status_code==200
    assert post(r,"admin/1/appoint_primary").status_code==403
    assert write(r,"sandbox/loan_rate",percent="8").status_code==403
    assert post(p,f"admin/{other}/revoke").status_code==200
    assert post(p,f"admin/{other}/appoint").status_code==200
    assert post(q,f"admin/{other}/revoke").status_code==200
    with transaction(api.state.engine) as db:
        assert db.scalar(select(AuditEvent.actor).where(AuditEvent.action=="appoint_primary",
                                                       AuditEvent.entity_id==uid))==1
