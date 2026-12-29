import json
import pytest
from datetime import date,timedelta
from sqlalchemy import select
from app.db.engine import transaction
from app.modules.finance import loan_lab,loans,ledger,upi
from test_identity import api,primary,client,identity,verified,login,post
from test_workspace import pair,write
from test_finance import send,DAY
from test_manual_finance import transfer
from test_upi import PAYEE,APPROVE

REQUEST=dict(amount=50000,days=7,purpose="Synthetic",note="Flexible Repayment",
             accept_rate="confirmed",accepted_rate_bps=500)
YES=dict(target=1,choice="approve")
DIRECT=dict(target=1,reason="Synthetic urgent request",confirmed="confirmed")


def test_direct_approval(api,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from test_workspace import write
    p,c,uid=pair(api)
    voter=client(api)
    data=identity(3)
    third=verified(api,voter,data)
    assert post(p,f"admin/{third}/approve").status_code==200
    assert login(voter,data).status_code==200
    loan_lab.attach(api)
    send(c,"request",**REQUEST)
    page=p.get("/loans").text
    assert all(label in page for label in ("Approve After Voting","Direct Approve","Reject Loan"))
    assert "Direct Approve" not in c.get("/loans").text
    send(voter,"vote",target=1,choice="reject")
    send(voter,"direct_approve",403,**DIRECT)
    send(p,"direct_approve",422,target=1,reason="Missing confirmation")
    send(p,"direct_approve",422,**dict(DIRECT,reason="   "))
    send(p,"direct_approve",422,**DIRECT,actor=uid)
    with monkeypatch.context() as m:
        m.setattr(loans,"balances",lambda db:dict(available=49999))
        send(p,"direct_approve",409,**DIRECT)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:write(p,"sandbox/direct_approve",**DIRECT).status_code,range(2)))
    assert sorted(results)==[200,409]
    send(p,"vote",403,**YES)
    assert write(p,"workspace",mode="member").status_code==200
    send(p,"vote",409,**YES)
    assert "Cast vote" not in p.get("/voting").text
    assert write(p,"workspace",mode="admin").status_code==200
    send(p,"decide",409,target=1,choice="reject")
    for viewer in (p,c,voter):
        assert loans.DIRECT in viewer.get("/notifications").text
    assert p.get("/voting").status_code==403
    page=c.get("/loans").text
    assert loans.DIRECT in page and DIRECT["reason"] not in page
    page=p.get("/loans").text
    assert "Test Person (#1)" in page and DIRECT["reason"] in page
    with transaction(api.state.loan_engine) as db:
        poll=db.get(loans.Request,1)
        assert loans.vote_counts(db,poll)==(0,1,2)
        event=loans.decision_event(db,poll)
        assert event.actor==poll.decided_by==1 and event.occurred_at==poll.decided_at
        assert event.changes["method"]==loans.DIRECT and poll.decided_at<poll.closes_at
    fields=dict(target=1,member=uid,method="IMPS",amount=50000,day=DAY,ref="123456789012",
                checked="confirmed",width=0,height=0)
    assert transfer(p,fields,b"").status_code==200
    assert transfer(p,dict(fields,ref="OTHER"),b"").status_code==409


def test_secondary_direct_and_rejection(api,monkeypatch):
    p,c,uid=pair(api)
    data=identity(3)
    other=client(api)
    third=verified(api,other,data)
    assert post(p,f"admin/{third}/approve").status_code==200
    assert post(p,f"admin/{third}/appoint").status_code==200
    assert login(other,data).status_code==200
    loan_lab.attach(api)
    assert write(p,"workspace",mode="member").status_code==200
    send(p,"request",**REQUEST)
    assert write(p,"workspace",mode="admin").status_code==200
    send(p,"direct_approve",409,**DIRECT)
    send(c,"request",**REQUEST)
    send(other,"decide",target=2,choice="reject")
    send(p,"direct_approve",409,**dict(DIRECT,target=2))
    send(c,"request",**REQUEST)
    assert post(p,f"admin/{uid}/suspend").status_code==200
    send(other,"direct_approve",409,**dict(DIRECT,target=3))
    at=loans.now()+timedelta(hours=25)
    monkeypatch.setattr(loans,"now",lambda:at)
    send(other,"decide",409,**YES)
    send(other,"direct_approve",**DIRECT)
    assert loans.DIRECT in p.get("/loans").text


@pytest.mark.parametrize("elapsed,partial",[(0,False),(0,True),(1,False),(1,True)])
def test_immediate_repayment(api,monkeypatch,elapsed,partial):
    from datetime import datetime,UTC
    p,c,uid=pair(api)
    at=datetime(2027,1,31,18,29,tzinfo=UTC)
    monkeypatch.setattr(ledger,"now",lambda:at)
    monkeypatch.setattr(loans,"now",lambda:at)
    send(p,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    loan_lab.attach(api)
    send(c,"request",**REQUEST)
    send(p,"direct_approve",**DIRECT)
    fields=dict(target=1,member=uid,method="IMPS",amount=50000,day="2027-01-31",
                ref="123456789012",checked="confirmed",width=0,height=0)
    assert transfer(p,fields,b"").status_code==200
    assert 'min="2027-01-31" value="2027-01-31"' in c.get("/loans").text
    # Cross midnight IST without changing the operating system clock.
    at+=timedelta(minutes=2*elapsed)
    interest=89*elapsed
    quote="/api/v1/sandbox/loans/1/balance?day="+ledger.today().isoformat()
    assert p.get(quote).status_code==403
    result=c.get(quote).json()
    assert result["principal"]=="50000" and result["interest"]==str(interest)
    assert result["elapsed"]==elapsed and result["chargeable"]==7 and result["payoff_interest"]=="625"
    future=c.get("/api/v1/sandbox/loans/1/balance?day=2027-02-08").json()
    assert future["estimate"] and future["chargeable"]==8 and future["payoff_interest"]=="714"
    assert "minimum of seven days' interest" in c.get("/loans").text
    def pay(number,amount):
        nonlocal at
        utr=str(number)*12
        body=dict(receiver=1,loan=1,day=ledger.today().isoformat(),width=1,height=1,amount=amount,utr=utr,
                  mode="custom" if number==1 and partial else "full")
        if body["mode"]=="custom":
            body["portion"]=20000
        if number==1:
            for forged,code in [({"day":str(ledger.today()+timedelta(days=1))},409),
                                ({"day":str(ledger.today()-timedelta(days=1))},409),
                                ({"days":0},422),({"amount":50000},409)]:
                invalid=c.post("/api/v1/sandbox/upi/loans/submit",content=json.dumps(body|forged).encode()+b"\nrgba",
                               headers={"X-CSRF-Token":c.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"})
                assert invalid.status_code==code
        response=c.post("/api/v1/sandbox/upi/loans/submit",content=json.dumps(body).encode()+b"\nrgba",
                        headers={"X-CSRF-Token":c.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"})
        assert response.status_code==200
        assert "Repayment awaiting" in c.get("/loans").text
        send(p,"upi/loans/approve",409,target=number,utr=utr,checked="confirmed")
        send(p,"upi/loans/approve",409,target=number,utr=utr,checked="confirmed",
             verified_day=str(ledger.today()-timedelta(days=1)))
        if not partial:
            at+=timedelta(days=10)
        send(p,"upi/loans/approve",target=number,utr=utr,checked="confirmed",verified_day=body["day"])
        with transaction(api.state.loan_engine) as db:
            receipt=db.scalar(select(ledger.Journal).where(ledger.Journal.kind=="repay").order_by(ledger.Journal.id.desc()))
            assert receipt.business_date.isoformat()==body["day"]
    if partial:
        first=304 if elapsed else 250
        pay(1,20000+first)
        with transaction(api.state.loan_engine) as db:
            assert loans.outstanding(db,loan=1)==(30000,0)
        assert "Repay Loan" in c.get("/loans").text
        loan=c.get("/loans").text
        assert 'max="50000" value="20000"' in loan and "40%" in loan
        assert "Interest received</dt><dd>"+ledger.money(first) in loan
        assert "Pending interest</dt><dd>"+ledger.money(0) in loan
        pay(2,30000+625-first)
    else:
        pay(1,50625)
    page=c.get("/loans").text
    assert 'data-state="Completed"' in page and 'max="50000" value="50000"' in page
    assert "Interest received</dt><dd>"+ledger.money(625) in page
    assert "Repay Loan" not in page and "Receipt TF-" in page and "Submit Loan Request" in page
    with transaction(api.state.loan_engine) as db:
        assert loans.outstanding(db,loan=1)==(0,0)
        assert ledger.balances(db)["available"]==1000000+625


def test_anniversary_repayments_and_notices(api,monkeypatch):
    from datetime import datetime,UTC
    p,c,uid=pair(api)
    at=datetime(2027,12,23,6,tzinfo=UTC)
    monkeypatch.setattr(ledger,"now",lambda:at)
    monkeypatch.setattr(loans,"now",lambda:at)
    send(p,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    loan_lab.attach(api)
    assert "minimum of seven days' interest" in c.get("/loans").text
    send(c,"request",**dict(REQUEST,amount=100000,days=120,note="Monthly Interest Payment"))
    send(p,"direct_approve",**DIRECT)
    fields=dict(target=1,member=uid,method="IMPS",amount=100000,day="2027-12-23",
                ref="123456789012",checked="confirmed",width=0,height=0)
    assert transfer(p,fields,b"").status_code==200
    quote=c.get("/api/v1/sandbox/loans/1/balance?day=2027-12-23").json()
    assert (quote["elapsed"],quote["chargeable"],quote["payoff_interest"])==(0,7,"1129")
    assert int(quote["principal"])+int(quote["payoff_interest"])==101129
    page=c.get("/loans").text
    assert "₹11.29" in page and "₹1,011.29" in page and "Minimum interest for full payment" in page
    assert page.count("minimum of seven days' interest")==2
    assert 'data-factor="3500" data-divisor="310000" data-remainder="155000"' in page
    send(p,"loan_rate",percent="8")
    def state():
        with transaction(api.state.loan_engine) as db:
            return loans.schedule(db,db.get(loans.Request,1),ledger.today())
    def pay(n,mode,amount,expected=200):
        ref=str(n)*12
        body=dict(receiver=1,loan=1,day=ledger.today().isoformat(),width=1,height=1,
                  amount=amount,utr=ref,mode=mode)
        if mode=="custom":
            body["portion"]=40000
        response=c.post("/api/v1/sandbox/upi/loans/submit",content=json.dumps(body).encode()+b"\nrgba",
                        headers={"X-CSRF-Token":c.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"})
        assert response.status_code==expected
        if expected==200:
            send(p,"upi/loans/approve",target=n,utr=ref,checked="confirmed",verified_day=str(ledger.today()))
            send(p,"upi/loans/approve",409,target=n,utr=ref,checked="confirmed")
    assert state()["current"]==0
    pay(1,"interest",1,409)
    at=datetime(2028,1,20,6,tzinfo=UTC)
    for _ in range(2):
        assert c.get("/notifications").text.count("Interest due 2028-01-23")==1
    at+=timedelta(days=3)
    assert state()["current"]==5000
    page=c.get("/loans").text
    assert all(name in page for name in ("Pay Interest Only","Full Payment","Customized Payment"))
    pay(1,"interest",5001,409)
    pay(1,"full",5000,409)
    pay(1,"custom",5000,409)
    pay(1,"interest",2000)
    assert state()["principal"]==100000 and state()["current"]==3000
    at+=timedelta(days=1)
    assert "Interest overdue since 2028-01-23" in c.get("/notifications").text
    at=datetime(2028,2,23,6,tzinfo=UTC)
    assert state()["previous"]==3000 and state()["current"]==5000
    pay(2,"interest",3500)
    assert state()["previous"]==0 and state()["current"]==4500
    assert "Interest overdue since" not in c.get("/notifications").text
    pay(3,"custom",44500)
    assert state()["principal"]==60000 and state()["current"]==0
    at=datetime(2028,3,23,6,tzinfo=UTC)
    assert state()["current"]==3000
    pay(4,"full",63000)
    at+=timedelta(days=40)
    assert state()["principal"]==0 and state()["next_due"] is None
    assert "Interest overdue" not in c.get("/notifications").text
    with transaction(api.state.loan_engine) as db:
        assert ledger.balances(db)["available"]==1013000
        assert loans.outstanding(db,loan=1)==(0,0)
        assert db.scalars(select(ledger.Notice).where(ledger.Notice.event_key=="interest:1:2028-01-23:soon")).one()


def test_math():
    from app.modules.finance.anniversary import anniversary,calculate
    from types import SimpleNamespace
    start=date(2027,1,31)
    payment=SimpleNamespace(business_date=date(2027,2,14),details=dict(principal=40000,interest=2500))
    state=calculate(start,date(2027,2,20),100000,500,date(2027,2,28),[payment])
    assert state["earned"]==4000 and state["principal"]==60000
    assert state["previous"]==643 and state["current"]==857
    assert state["next_due"]==date(2027,2,28)
    for year,days in [(2027,28),(2028,29)]:
        start=date(year,1,31)
        assert anniversary(start,1)==date(year,2,days)
        assert anniversary(start,2)==date(year,3,31)
    assert anniversary(date(2026,12,23),1)==date(2027,1,23)
    assert loans.prorated(31000,500,date(2028,1,31),date(2028,3,1))==50+29*53
    assert loans.prorated(310,500,date(2027,1,1),date(2027,1,3))==2
    assert loans.proportional(1,1,1)==(0,1)
    assert loans.proportional(50000,100,5010)==(5000,10)
    assert loans.anniversary(date(2028,2,29))==date(2029,2,28)


def test_no_voters(api):
    p=primary(api)
    loan_lab.attach(api)
    assert write(p,"workspace",mode="member").status_code==200
    send(p,"request",409,**REQUEST)


def test_persistence_and_competing_requests(api,tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from test_workspace import write
    p,c,uid=pair(api)
    file=tmp_path/"sandbox.sqlite3"
    loan_lab.attach(api,file)
    now=loans.now()
    monkeypatch.setattr(loans,"now",lambda:now-timedelta(hours=25))
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:write(c,"sandbox/request",**REQUEST).status_code,range(2)))
    assert sorted(results)==[200,409]
    assert write(p,"workspace",mode="member").status_code==200
    send(p,"vote",**YES)
    api.state.loan_engine.dispose()
    loan_lab.attach(api,file)
    assert "100.00%" in p.get("/voting").text
    monkeypatch.setattr(loans,"now",lambda:now)
    assert write(p,"workspace",mode="admin").status_code==200
    original=loans.balances
    monkeypatch.setattr(loans,"balances",lambda db:dict(available=49999))
    send(p,"decide",409,**YES)
    monkeypatch.setattr(loans,"balances",original)
    send(p,"decide",**YES)
    monkeypatch.setattr(loans,"balances",lambda db:dict(available=49999))
    fields=dict(target=1,member=uid,method="IMPS",amount=50000,day=DAY,ref="123456789012",
                checked="confirmed",width=0,height=0)
    assert transfer(p,fields,b"").status_code==409
    api.state.loan_engine.dispose()


def test_lab(api,monkeypatch):
    # Simulate an existing daily agreement, then switch defaults before repayment.
    active=loans.SANDBOX
    monkeypatch.setattr(loans,"SANDBOX",active.model_copy(update={"interest":"daily_simple"}))
    p,c,uid=pair(api)
    other=client(api)
    data=identity(3)
    third=verified(api,other,data)
    assert post(p,f"admin/{third}/approve").status_code==200
    assert post(p,f"admin/{third}/appoint").status_code==200
    assert login(other,data).status_code==200
    send(p,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    loan_lab.attach(api)
    send(p,"request",403,**REQUEST)
    assert write(p,"workspace",mode="member").status_code==200
    application=p.get("/loans").text
    assert "Apply for a Loan" in application and "sandbox loan" not in application.lower()
    assert "Testing mode" in application and "Testing mode" in c.get("/voting").text
    assert "Submit Loan Request" in application and "Proposed repayment plan" not in application
    assert all(plan in application for plan in loans.PLANS)
    send(p,"request",409,**dict(REQUEST,note="Unlisted"))
    at=loans.now()
    monkeypatch.setattr(loans,"now",lambda:at-timedelta(hours=24))
    for change,code in [({"amount":49999},409),({"amount":1000001},409),({"days":6},422),({"days":367},422)]:
        send(p,"request",code,**(REQUEST|change))
    send(p,"request",**REQUEST)
    monkeypatch.setattr(loans,"SANDBOX",active)
    send(p,"request",409,**REQUEST)
    assert "Testing mode · Loan vote" in c.get("/notifications").text
    send(p,"vote",409,**YES)
    send(c,"vote",**YES)
    send(c,"vote",409,**YES)
    assert "50.00%" in other.get("/voting").text
    send(other,"decide",409,**YES)
    monkeypatch.setattr(loans,"now",lambda:at)
    send(other,"vote",409,**YES)
    assert write(p,"workspace",mode="admin").status_code==200
    send(p,"decide",409,**YES)
    send(c,"decide",403,**YES)
    send(other,"decide",**YES)
    assert loans.VOTED in p.get("/loans").text
    send(other,"direct_approve",409,**DIRECT)
    fields=dict(target=1,member=1,method="IMPS",amount=50000,day=DAY,ref="123456789012",
                checked="confirmed",width=1,height=1)
    assert transfer(other,fields).status_code==200
    assert transfer(other,fields).status_code==409
    assert "Repay Loan" not in p.get("/loans").text
    assert write(p,"workspace",mode="member").status_code==200
    assert "Repay Loan" in p.get("/loans").text
    def submit(amount,utr):
        body=dict(receiver=1,loan=1,day=ledger.today().isoformat(),width=1,height=1,amount=amount,utr=utr)
        return p.post("/api/v1/sandbox/upi/loans/submit",content=json.dumps(body).encode()+b"\nrgba",
                      headers={"X-CSRF-Token":p.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"}).status_code
    monkeypatch.setattr(ledger,"now",lambda:at+timedelta(days=10))
    day=date.fromisoformat(DAY)
    interest=loans.prorated(50000,500,day,ledger.today())
    assert submit(50001+interest,APPROVE["utr"])==409
    assert submit(20000,APPROVE["utr"])==200
    assert "Loan #1" in other.get("/loans").text
    assert write(p,"workspace",mode="admin").status_code==200
    send(p,"upi/loans/approve",409,**APPROVE)
    assert write(p,"workspace",mode="member").status_code==200
    send(other,"upi/loans/approve",**APPROVE,verified_day=str(ledger.today()))
    send(other,"upi/loans/approve",409,**APPROVE)
    assert submit(1,APPROVE["utr"])==409
    principal,share=loans.proportional(50000,interest,20000)
    with transaction(api.state.loan_engine) as db:
        assert loans.outstanding(db,loan=1)==(50000-principal,interest-share)
    start=ledger.today()
    monkeypatch.setattr(ledger,"now",lambda:at+timedelta(days=12))
    final=30000+interest+loans.prorated(50000-principal,500,start,ledger.today())
    assert submit(final,"222222222222")==200
    send(other,"upi/loans/approve",**dict(APPROVE,target=2,utr="222222222222",verified_day=str(ledger.today())))
    assert "Closed" in p.get("/loans").text
    assert write(p,"workspace",mode="admin").status_code==200
    send(p,"loan_rate",percent="6.25")
    assert write(p,"workspace",mode="member").status_code==200
    send(p,"request",409,**REQUEST)
    send(p,"request",**dict(REQUEST,accepted_rate_bps=625))
    with transaction(api.state.loan_engine) as db:
        assert db.get(loans.Request,1).terms["monthly_rate_bps"]==500
        assert db.get(loans.Request,2).terms["monthly_rate_bps"]==625
        assert loans.outstanding(db,loan=1)==(0,0)
        assert ledger.balances(db)["available"]==1000000+final-30000
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(loans.Request.id))
        assert not db.scalar(select(ledger.Journal.id))
