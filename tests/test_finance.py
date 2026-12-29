from datetime import timedelta
from io import StringIO
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select,func
from app.db.engine import transaction
from app.modules.contributions import service as fund
from app.modules.finance import ledger, loans, teampay, inputs
from app.modules.finance.models import Journal, Line, Order, Entry, Request
from app.modules.identity.models import User
from app.modules.identity.security import Denied,now
from test_identity import api
from test_workspace import pair,write

DAY=ledger.today().isoformat()
DEST=teampay.DESTINATION


def send(c,action,code=200,**params):
    r=write(c,"sandbox/"+action,**params)
    assert r.status_code==code, (action,r.text)


@pytest.fixture
def team(api):
    p,c,uid=pair(api)
    with transaction(api.state.engine) as db:
        at=now()
        key=fund.month(at)
        db.add(fund.Policy(start=key,admins_pay=True,join_month=True,approved_by=1,created_at=at))
        db.add(fund.Rate(effective_month=key,amount=20000,set_by=1,created_at=at))
        db.flush()
        fund.generate(db,at)
        fund.generate(db,at+timedelta(days=32))
        items=[dict(id=r["id"],amount=10000) for r in fund.history(db,uid)]
    return p,c,uid,items


def collect(team,method="CASH"):
    p,c,uid,items=team
    send(p,"order",member=uid,ref="ORDER",method=method,items=items,amount=20000)
    details=dict(link=1,amount=20000,ref="VOUCHER",day=DAY,checked="confirmed",destination=DEST)
    if method=="GATEWAY":
        details.update(ref="SIM-1",gateway="simulated-capture")
    send(p,"verify",**details)
    return details


def test_pages_and_denials(team):
    p,c,uid,items=team
    for path in ("teampay","ledger","loans","voting","expenses"):
        assert p.get("/"+path).status_code==(403 if path=="voting" else 200)
        assert c.get("/"+path).status_code==(403 if path in ("ledger","expenses") else 200)
    send(c,"order",403,method="CASH",items=items,amount=20000,ref="ONE")
    send(c,"order",403,member=1,method="UPI",items=items,amount=20000,ref="ONE")
    send(c,"order",409,method="UPI",items=items*2,amount=40000,ref="TWO")
    send(c,"request",403,amount=500,days=10,purpose="Trial",note="Plan")


def test_bank_evidence_and_qr(team,api):
    p,c,uid,items=team
    send(c,"order",method="UPI",items=items,amount=20000,ref="UPI")
    assert "sandbox:upi://" in c.get("/teampay").text
    data=dict(day=DAY,amount=20000,ref="BANK-1",destination=DEST)
    v=dict(data,link=1,target=1,checked="confirmed")
    send(c,"verify",403,**v)
    send(p,"verify",422,utr="user claim",**v)
    send(p,"verify",404,**v)
    send(p,"statement",side="credit",**data)
    send(p,"verify",409,**dict(v,destination="wrong"))
    send(p,"verify",409,**dict(v,amount=19999))
    send(p,"verify",**v)
    send(p,"verify",409,**v)
    assert "TF-1" in c.get("/teampay").text
    with transaction(api.state.engine) as db:
        assert db.get(Entry,1).matched
        assert ledger.balances(db)["bank"]==20000


def test_cash_refund_expense_deposit(team,api,monkeypatch):
    from test_upi import PAYEE
    from app.modules.finance import upi
    p,c,uid,items=team
    details=collect(team)
    send(p,"verify",409,**details)
    assert "TF-1" in c.get("/notifications").text
    data=dict(day=DAY,ref="RET",target=1,items=[items[0]],amount=10000,note="Correction")
    send(p,"refund",**data)
    send(p,"refund",409,**dict(data,ref="MORE"))
    send(p,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    send(p,"deposit",rupees="60",receiver=1,checked="confirmed",day=DAY,ref="DEP")
    send(p,"statement",amount=6000,day=DAY,ref="DEP",side="credit",destination=DEST)
    send(p,"investigate",target=1,note="Review")
    send(p,"match",target=1,link=3)
    send(p,"deposit",409,rupees="60",receiver=1,checked="confirmed",day=DAY,ref="DEP2")
    args=dict(asset="bank",day=DAY,ref="EXP",amount=3000,title="Tea",note="Meeting",category="Food")
    send(p,"expense",422,attachment="<html>",**args)
    send(p,"expense",attachment="Private receipt",**args)
    assert c.get("/api/v1/expenses/4/receipt").status_code==403
    assert p.get("/api/v1/expenses/4/receipt").text=="Private receipt"
    send(p,"correct",target=4,note="Mistake")
    send(p,"reverse",target=4,ref="REV",note="Correction")
    send(p,"reverse",409,target=4,ref="REV2",note="Correction")
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["available"]==10000
        assert ledger.balances(db)["contributions"]==-10000
        assert fund.history(db,uid)[0]["status"]=="Pending"
        assert not any(db.scalars(select(func.sum(Line.delta)).group_by(Line.journal)))


def test_gateway_fees(team,api):
    p,*_=team
    collect(team,"GATEWAY")
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["available"]==0
    send(p,"settle",ref="SET",day=DAY,fee=250,target=1)
    send(p,"settle",409,ref="SET2",day=DAY,fee=250,target=1)
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["available"]==19750
        assert ledger.balances(db)["fees"]==250


def test_loan_gates_and_repayment(team,api,monkeypatch):
    p,c,uid,items=team
    collect(team)
    monkeypatch.setattr(loans,"APPROVED",loans.Policy(threshold_percent=100,deadline_hours=1,
        rate_bps=500,interest="flat_term_bps",voters="active_except_borrower",borrowers="active_members",
        denominator="electorate",schedule="single_maturity_days",rounding="half_up"))
    with transaction(api.state.engine) as db:
        ledger.post(db,db.get(User,1),"fixture","funding","SIM:FUNDING",ledger.today(),
                    {"cash":180000,"contributions":-180000},{})
    send(c,"request",amount=100000,days=30,purpose="Private purpose",note="Synthetic",accepted_rate_bps=500,accept_rate="confirmed")
    assert write(p,"workspace",mode="member").status_code==200
    assert "Private purpose" not in p.get("/voting").text
    send(c,"vote",409,target=1,choice="approve")
    send(p,"vote",target=1,choice="approve")
    send(p,"vote",409,target=1,choice="approve")
    assert write(p,"workspace",mode="admin").status_code==200
    send(p,"decide",409,target=1,choice="approve")
    send(p,"disburse",409,target=1,ref="PAY",asset="cash")
    at=now()+timedelta(hours=2)
    monkeypatch.setattr(loans,"now",lambda:at)
    send(p,"decide",target=1,choice="approve")
    send(p,"disburse",target=1,ref="PAY",asset="cash")
    send(p,"disburse",409,target=1,ref="PAY2",asset="cash")
    send(p,"repay",target=1,ref="REPAY",day=DAY,asset="cash",
         amount=52500,checked="confirmed")
    with transaction(api.state.engine) as db:
        assert loans.outstanding(db,loan=1)==(50000,2500)
        assert ledger.balances(db)["available"]==152500
    assert "Total payable" in c.get("/loans").text
    send(p,"undo_repayment",target=1,link=5,ref="REV",note="Correct split")
    send(p,"undo_repayment",409,target=1,link=5,ref="REV2",note="Duplicate")
    with transaction(api.state.engine) as db:
        assert loans.outstanding(db,loan=1)==(100000,5000)
        assert ledger.balances(db)["available"]==100000


def test_rollback(api,team):
    with pytest.raises(RuntimeError), transaction(api.state.engine) as db:
        ledger.post(db,db.get(User,1),"test","test","test",ledger.today(),{"bank":5,"contributions":-5},{})
        raise RuntimeError()
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["bank"]==0
        with pytest.raises(Denied):
            ledger.post(db,db.get(User,1),"test","test","test",ledger.today(),{"bank":5,"contributions":-4},{})


def test_revision():
    out=StringIO()
    cfg=Config("alembic.ini",output_buffer=out)
    command.upgrade(cfg,"0003:0004",sql=True)
    assert out.getvalue().count("ENGINE=InnoDB")==9
    command.downgrade(cfg,"0004:0003",sql=True)
    assert out.getvalue().count("DROP TABLE")==9


def test_competing_orders_and_stale_liquidity(team,api):
    p,c,uid,items=team
    for key in ("ONE","TWO"):
        send(p,"order",method="CASH",member=uid,items=[dict(id=items[0]["id"],amount=20000)],
             amount=20000,ref=key)
    for key in (1,2):
        send(p,"verify",200 if key==1 else 409,link=key,amount=20000,ref=f"REF-{key}",
             day=DAY,checked="confirmed",destination=DEST)
    send(p,"expense",asset="cash",title="Paper",note="Trial",category="General",amount=15000,
         day=DAY,ref="ONE")
    send(p,"expense",409,asset="cash",title="Chair",note="Trial",category="General",amount=15000,
         day=DAY,ref="TWO")
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["cash"]==5000


def test_concurrent_cash_spends(api,team,tmp_path):
    """SQLite substitutes BEGIN IMMEDIATE for the production primary-row write lock."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    p,c,uid,items=team
    collect(team)
    engine=create_engine("sqlite:///"+str(tmp_path/"synthetic.db"))
    @event.listens_for(engine,"connect")
    def setup(conn,_):
        conn.create_collation("ascii_bin", lambda a,b:(a>b)-(a<b))
        conn.execute("PRAGMA foreign_keys=ON")
    with api.state.engine.connect() as source,engine.connect() as dest:
        source.connection.driver_connection.backup(dest.connection.driver_connection)
    barrier=Barrier(2)
    def spend(key):
        barrier.wait(timeout=10)
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                with Session(connection) as db:
                    ledger.lock(db)
                    ledger.post(db,db.get(User,1),"expense",key,key,ledger.today(),
                                {"cash":-15000,"expenses":15000},{})
                    db.commit()
            return 200
        except Denied as exc:
            return exc.status
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(spend,("a","b")))==[200,409]
        with transaction(engine) as db:
            assert ledger.balances(db)["cash"]==5000
    finally:
        engine.dispose()
