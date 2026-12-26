from datetime import datetime,timedelta
import hashlib
from io import BytesIO,StringIO
import sqlite3
from zipfile import ZipFile
from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select
from app.modules.operations import archive,documents,reminders,reports
from app.modules.operations.models import Batch,Imported,Delivery,Attempt,Plan
from app.modules.finance.models import Notice
from app.modules.contributions.service import IST
from app.db.engine import transaction
from test_finance import team,collect,send,DAY,DEST
from test_identity import api,primary,client
from test_workspace import write

ROWS=[archive.HEADER,["MEMBER","M1","M1","2020-01-01","","","","Example Person"],
      ["CONTRIBUTION","M1","C1","2020-02-04",20000,"UPI","",""],
      ["LOAN","M1","L1","2020-03-04",50000,"CASH","",""],
      ["INTEREST","M1","I1","2020-04-03",500,"","L1",""],
      ["REPAYMENT","M1","R1","2020-04-04",50500,"CASH","L1",""]]


def test_settings_panel(api,team):
    from app.modules.audit.models import AuditEvent
    p,c,uid,items=team
    send(p,"upi/configure",name="Fixture Fund",vpa="fixture@example")
    page=p.get("/contributions").text
    for value in ("₹200.00","Contribute","Approval month","fixture@example","/teampay#receiver",
                  "Suggested dates","1, 5, 10, 15, 20, 25, 30","Manual administrator approval"):
        assert value in page
    path="reminders?source=contributions"
    setting=dict(days="31, 1, 5, 5",clock="10:45",mode="enable")
    assert write(c,path,**setting).status_code==403
    for invalid in ("0","32","1,,2","1_0"):
        assert write(p,path,**dict(setting,days=invalid)).status_code==422
    assert write(p,path,**setting).json()["next"]=="/contributions"
    assert "Enabled · 10:45 IST" in p.get("/contributions").text
    with transaction(api.state.engine) as db:
        plan=reminders.latest(db)
        assert plan.days==[1,5,31]
        assert not reminders.scheduled(plan,datetime(2032,4,30,11,tzinfo=IST))
        assert reminders.scheduled(plan,datetime(2032,5,31,11,tzinfo=IST))
        event=db.scalar(select(AuditEvent).where(AuditEvent.action=="reminders.enable"))
        assert event.entity_id==plan.id and event.changes["days"]==plan.days
    assert write(p,path,**dict(setting,mode="pause")).status_code==200
    assert "Disabled · 10:45 IST" in p.get("/contributions").text
    assert "1, 5, 31" in p.get("/notifications").text


def upload(c,data):
    return c.post("/api/v1/imports/preview",content=data,headers={
        "content-type":documents.MIME+"sheet","X-CSRF-Token":c.cookies["__Host-csrf"]})


@pytest.mark.parametrize("year,end",[(2024,29),(2025,28)])
def test_calendar(year,end):
    plan=Plan(active=True,clock="09:00",days=reminders.DAYS)
    for m,last in [(2,end),(3,31),(4,30)]:
        for day in range(1,last+1):
            at=datetime(year,m,day,9,tzinfo=IST)
            assert not reminders.scheduled(plan,at-timedelta(seconds=1))
            assert reminders.scheduled(plan,at)==(day in (1,5,10,15,20,25,30))


def test_import_privacy_replay_and_integrity(api,team):
    p,c,*_=team
    book=documents.excel(ROWS)
    assert documents.read_book(p.get("/api/v1/imports/template").content)==[archive.HEADER]
    assert upload(c,book).status_code==403
    assert upload(p,b"untrusted").status_code==422
    assert upload(p,documents.excel(ROWS+ROWS[1:2])).status_code==409
    assert upload(p,book).status_code==200
    assert "Example Person" in p.get("/imports?batch=1").text
    assert c.get("/imports?batch=1").status_code==403
    confirm=dict(uid=1,digest=hashlib.sha256(book).hexdigest(),confirm="archive")
    assert write(p,"imports/confirm",**dict(confirm,digest="0"*64)).status_code==409
    assert write(p,"imports/confirm",**confirm).status_code==200
    assert write(p,"imports/confirm",**confirm).status_code==409
    assert upload(p,book).status_code==409
    assert upload(p,documents.excel(ROWS[:-1])).status_code==409
    with transaction(api.state.engine) as db:
        assert len(db.scalars(select(Imported)).all())==5
        assert b"Example Person" not in db.get(Batch,1).encrypted


def test_reports_and_recovery(api,team):
    p,c,uid,_=team
    collect(team)
    year=DAY[:4]
    assert c.get("/reports").status_code==200
    for path in ("/admin","/reports","/ledger"):
        assert "Fund Transactions" in p.get(path).text
    assert "<h1>Fund Transactions</h1>" in p.get("/ledger").text
    for name in reports.available(True):
        for fmt in ("xlsx","pdf"):
            path=f"/api/v1/reports/{name}/{fmt}?year={year}"
            response=p.get(path)
            assert response.status_code==200 and response.headers["cache-control"]=="no-store"
            if name=="ledger":
                assert "Fund-Transactions" in response.headers["content-disposition"]
                if fmt=="pdf":
                    assert b"Fund Transactions".hex().encode() in response.content
            assert c.get(path).status_code==(403 if name in reports.STAFF else 200)
            if fmt=="xlsx":
                with ZipFile(BytesIO(response.content)) as z:
                    assert z.testzip() is None
                    if name=="ledger":
                        assert b"Fund Transactions" in z.read("xl/workbook.xml")
                    sheet=z.read("xl/worksheets/sheet1.xml")
                    if name=="balance":
                        assert b"20000" in sheet
            else:
                assert response.content.startswith(b"%PDF") and response.content.endswith(b"%%EOF\n")
    assert client(api).get(path).status_code==401
    restored=sqlite3.connect(":memory:")
    with api.state.engine.connect() as src:
        src.connection.driver_connection.backup(restored)
    restored.create_collation("ascii_bin",lambda a,b:(a>b)-(a<b))
    assert restored.execute("PRAGMA integrity_check").fetchone()==("ok",)
    assert restored.execute("SELECT SUM(delta) FROM journal_lines").fetchone()==(0,)
    assert restored.execute("SELECT SUM(amount) FROM payment_splits").fetchone()==(20000,)
    restored.close()


@pytest.mark.parametrize("method",["CASH","UPI"])
def test_delivery_retry_cancel_and_payment(api,team,method):
    p,c,uid,items=team
    engine=api.state.engine
    at=datetime.fromisoformat(DAY).replace(day=5,hour=10,tzinfo=IST)
    assert write(c,"reminders",days="5",clock="09:00",mode="enable").status_code==403
    assert write(p,"reminders",days="5,5",clock="09:00",mode="enable").status_code==200
    def fail(*args):
        raise ConnectionRefusedError()
    reminders.tick(engine,fail,lambda:at)
    reminders.tick(engine,fail,lambda:at)
    with transaction(engine) as db:
        assert len(db.scalars(select(Delivery)).all())==4
        assert len(db.scalars(select(Attempt)).all())==4
    send(p,"order",member=uid,amount=20000,method=method,items=[dict(id=items[0]["id"],amount=20000)],ref="PAY")
    data=dict(amount=20000,day=DAY,destination=DEST,ref="PROOF")
    if method=="UPI":
        send(p,"statement",side="credit",**data)
    send(p,"verify",link=1,target=1,checked="confirmed",**data)
    sent=[]
    after=max(at+timedelta(minutes=5),reminders.now()+timedelta(minutes=5))
    reminders.tick(engine,lambda *args:sent.append(args),lambda:after)
    with transaction(engine) as db:
        d=db.scalar(select(Delivery).where(Delivery.recipient==uid,Delivery.channel=="email",
                                            Delivery.obligation.is_not(None)))
        assert d.state=="cancelled"
        assert len(db.scalars(select(Notice).where(Notice.recipient==uid)).all())==2
    assert any("verified" in msg[2] for msg in sent)
    assert "Delivery history" in c.get("/notifications").text


def test_upload_guards_and_formula_neutrality(api):
    c=primary(api)
    assert upload(c,b"x"*512001).status_code==413
    assert c.post("/api/v1/imports/preview",content=b"").status_code==403
    book=documents.excel([["=1+1"]])
    with ZipFile(BytesIO(book)) as z:
        assert b"<f>" not in z.read("xl/worksheets/sheet1.xml")
        bad=BytesIO()
        with ZipFile(bad,"w") as out:
            for name in z.namelist():
                out.writestr(name,z.read(name).replace(b"<is>",b"<f>1+1</f><is>"))
    assert upload(c,bad.getvalue()).status_code==422


def test_reverse_preview():
    output=StringIO()
    cfg=Config("alembic.ini",output_buffer=output)
    command.upgrade(cfg,"0004:0005",sql=True)
    assert output.getvalue().count("ENGINE=InnoDB")==5
    command.downgrade(cfg,"0005:0004",sql=True)
    assert output.getvalue().count("DROP TABLE")==5


def test_retry_ambiguous_and_partial(api,team):
    p,c,uid,_=team
    collect(team)
    assert write(p,"reminders",days="5",clock="09:00",mode="enable").status_code==200
    at=datetime.fromisoformat(DAY).replace(day=5,hour=15,tzinfo=IST)
    calls=[]
    def sender(*args):
        calls.append(args[2])
        if "outstanding" in args[2]:
            raise ConnectionRefusedError
        raise TimeoutError
    for step in (0,2,6,14,20):
        reminders.tick(api.state.engine,sender,lambda:at+timedelta(minutes=step))
    assert sum("outstanding" in m for m in calls)==8
    assert any("100.00" in m for m in calls)
    after=max(at+timedelta(days=1),reminders.now()+timedelta(minutes=2))
    reminders.tick(api.state.engine,sender,lambda:after)
    reminders.tick(api.state.engine,sender,lambda:after)
    assert sum("verified" in m for m in calls)==1
    with transaction(api.state.engine) as db:
        assert db.scalar(select(Delivery.state).where(Delivery.obligation.is_(None)))=="review"
        assert db.scalar(select(Delivery.state).where(Delivery.obligation.is_not(None),
                                                      Delivery.channel=="email"))=="failed"


def test_private_register_and_revocation(api,team):
    from test_identity import post
    p,c,uid,_=team
    collect(team)
    url="/api/v1/reports/register/xlsx?year="+DAY[:4]
    with ZipFile(BytesIO(c.get(url).content)) as book:
        xml=book.read("xl/worksheets/sheet1.xml")
        assert b"Partially paid" in xml and b"CASH" in xml and b"A3" in xml
        assert b'<c r="A3"><v>1</v>' not in xml and b'<c r="A2"><v>1</v>' not in xml
    assert post(p,f"admin/{uid}/suspend").status_code==200
    assert c.get(url).status_code==401


def test_concurrent_delivery_key(api,team):
    from sqlalchemy.exc import IntegrityError
    _,_,uid,items=team
    at=reminders.now()
    with transaction(api.state.engine) as db:
        data=dict(recipient=uid,obligation=items[0]["id"],event_key="due:example",
                  channel="email",scheduled=at.date(),due=at,state="queued")
        db.add(Delivery(**data))
        db.flush()
        with pytest.raises(IntegrityError),db.begin_nested():
            db.add(Delivery(**data))
            db.flush()
