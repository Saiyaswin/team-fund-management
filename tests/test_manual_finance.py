import json
from datetime import timedelta
from sqlalchemy import select
import pytest

from app.db.engine import transaction
from app.modules.finance import loans,ledger,upi
from app.modules.finance.models import Journal
from test_identity import api
from test_finance import team,send,DAY,collect
from test_upi import upload,PAYEE,APPROVE
from app.modules.audit.models import AuditEvent


def test_rate_settings_and_terms(approved,api):
    p,c,_=approved
    assert 'name="percent"' in p.get("/loans").text
    page=c.get("/loans").text
    assert "5.00% per month" in page and 'name="percent"' not in page
    send(c,"loan_rate",403,percent="6")
    send(p,"loan_rate",422,percent="-2")
    send(p,"loan_rate",percent="6.25")
    page=c.get("/loans").text
    assert "6.25% per month" in page and "Agreed monthly rate 5.00%" in page
    fields=dict(amount=50000,days=20,purpose="Fixture",note="Synthetic")
    send(c,"request",409,**fields)
    send(c,"request",409,**fields,accepted_rate_bps=500,accept_rate="confirmed")
    send(c,"request",409,**fields,accepted_rate_bps=625,accept_rate="confirmed")
    send(p,"loan_rate",percent="4")
    with transaction(api.state.engine) as db:
        assert loans.monthly_rate(db)==400
        assert db.get(loans.Request,1).terms["monthly_rate_bps"]==500
        assert db.get(loans.Request,2) is None
        events=db.scalars(select(AuditEvent).where(AuditEvent.action=="loans.monthly_rate")
                          .order_by(AuditEvent.id)).all()
        assert [e.changes["new_bps"] for e in events]==[625,400]
        assert events[0].changes["previous_bps"]==500 and events[0].actor==1


def test_manual_partial(approved,api):
    p,c,data=approved
    assert transfer(p,data).status_code==200
    page=c.get("/loans").text
    assert 'name="principal"' not in page and 'name="interest"' not in page
    for i,(amount,due) in enumerate([(2100,(98000,4900)),(8400,(90000,4500)),(94500,(0,0))],1):
        ref=str(i)*12
        assert upload(c,[],loan=1,amount=amount,utr=ref).status_code==200
        if i==1:
            assert "Administrator accounting split" not in p.get("/teampay").text
            send(p,"upi/approve",422,**dict(APPROVE,target=i,utr=ref,principal=2000,interest=100))
        send(p,"upi/approve",**dict(APPROVE,target=i,utr=ref))
        with transaction(api.state.engine) as db:
            assert loans.outstanding(db,loan=1)==due
    assert "Closed" in c.get("/loans").text


def test_settings_do_not_enable_lending(team):
    p,c,_,_=team
    send(p,"loan_rate",percent="3.50")
    page=c.get("/loans").text
    assert "3.50% per month" in page and "Apply for a Loan" not in page
    send(c,"request",403,amount=500,days=30,purpose="Test",note="Test",
         accepted_rate_bps=350,accept_rate="confirmed")


def transfer(c,fields,raw=b"rgba"):
    return c.post("/api/v1/sandbox/loans/disburse",content=json.dumps(fields).encode()+b"\n"+raw,
                  headers={"X-CSRF-Token":c.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"})


@pytest.fixture
def approved(team,api,monkeypatch,request):
    p,c,uid,_=team
    collect(team)
    with transaction(api.state.engine) as db:
        ledger.post(db,db.get(upi.User,1),"fixture","funding","SIM:FUNDING",ledger.today(),
                    {"bank":180000,"contributions":-180000},{})
    send(p,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    send(p,"deposit",rupees="200",receiver=1,checked="confirmed",day=DAY,ref="DEPOSIT")
    monkeypatch.setattr(loans,"APPROVED",loans.Policy(threshold_percent=100,deadline_hours=1,
        rate_bps=500,interest=getattr(request,"param","flat_term_bps"),voters="active_except_borrower",borrowers="active_members",
        denominator="electorate",schedule="single_maturity_days",rounding="half_up"))
    at=loans.now()
    monkeypatch.setattr(loans,"now",lambda:at-timedelta(hours=2))
    send(c,"request",amount=100000,days=30,purpose="Fixture",note="Synthetic",accepted_rate_bps=500,accept_rate="confirmed")
    from test_workspace import write
    assert write(p,"workspace",mode="member").status_code==200
    send(p,"vote",target=1,choice="approve")
    assert write(p,"workspace",mode="admin").status_code==200
    monkeypatch.setattr(loans,"now",lambda:at)
    send(p,"decide",target=1,choice="approve")
    return p,c,dict(target=1,member=uid,method="IMPS",amount=100000,day=DAY,ref="123456789012",
                    checked="confirmed",width=1,height=1)


def test_release_verification(approved,api):
    p,c,data=approved
    assert "Record manual bank disbursement" in p.get("/loans").text
    assert transfer(c,data).status_code==403
    assert transfer(p,dict(data,amount=1)).status_code==409
    assert transfer(p,dict(data,member=1)).status_code==409
    assert transfer(p,dict(data,checked="no")).status_code==422
    assert transfer(p,data).status_code==200
    assert transfer(p,dict(data,ref="SECOND")).status_code==409
    with transaction(api.state.engine) as db:
        journal=db.scalar(select(Journal).where(Journal.kind=="disburse"))
        assert journal.details["method"]=="IMPS"
        assert loans.outstanding(db,loan=1)==(100000,5000)
        assert ledger.balances(db)["bank"]==100000
        path=f"/api/v1/sandbox/loans/{journal.id}/proof"
    assert p.get(path).content.startswith(b"\x89PNG")
    assert c.get(path).status_code==403
    assert "Total payable" in c.get("/loans").text


def test_upi_repayment(approved,api):
    p,c,data=approved
    assert transfer(p,dict(data,width=0,height=0),b"").status_code==200
    page=c.get("/loans").text
    assert "Repay Loan" in page and "fund%40example" in page
    assert "Repay Loan" not in p.get("/loans").text
    from test_workspace import write
    assert upload(p,[],loan=1,amount=105000).status_code==403
    assert write(p,"workspace",mode="member").status_code==200
    assert upload(p,[],loan=1,amount=105000).status_code==409
    assert write(p,"workspace",mode="admin").status_code==200
    assert upload(c,[],loan=1,amount=105001).status_code==409
    assert upload(c,[],loan=1,amount=105000,utr=data["ref"]).status_code==409
    assert upload(c,[],loan=1,amount=105000).status_code==200
    assert upload(c,[],loan=1,amount=105000,utr="123456789013").status_code==409
    assert "Repayment awaiting" in c.get("/loans").text
    assert "Loan #1" in p.get("/teampay").text
    send(p,"upi/approve",409,**dict(APPROVE,utr="777777777777"))
    with transaction(api.state.engine) as db:
        assert loans.outstanding(db,loan=1)==(100000,5000)
    send(p,"upi/approve",**APPROVE)
    send(p,"upi/approve",409,**APPROVE)
    assert upload(c,[],loan=1,amount=1,utr="123456789014").status_code==409
    assert "Closed" in c.get("/loans").text
    with transaction(api.state.engine) as db:
        assert loans.outstanding(db,loan=1)==(0,0)
        balance=ledger.balances(db)
        assert balance["bank"]==205000 and balance["interest"]==-5000
        assert balance["contributions"]==-200000 and balance["accrued"]==0
        assert db.scalars(select(Journal).where(Journal.kind=="repay")).one().order_id


@pytest.mark.parametrize("approved",["zero"],indirect=True)
def test_partial_upi_and_reuse(approved,api):
    p,c,data=approved
    assert transfer(p,data).status_code==200
    assert upload(c,[],loan=1,amount=25000).status_code==200
    send(p,"deposit",409,rupees="10",receiver=1,checked="confirmed",ref=APPROVE["utr"],day=DAY)
    send(p,"upi/approve",**APPROVE)
    assert upload(c,[],loan=1,amount=25000).status_code==409
    with transaction(api.state.engine) as db:
        assert loans.outstanding(db,loan=1)==(75000,0)
    assert upload(c,[],loan=1,amount=75000,utr="222222222222").status_code==200
    send(p,"upi/approve",**dict(APPROVE,target=2,utr="222222222222"))
    assert "Closed" in c.get("/loans").text
