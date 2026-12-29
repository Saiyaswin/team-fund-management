import re
from datetime import timedelta,datetime,UTC
from sqlalchemy import select
from app.db.engine import transaction
from app.modules.audit.models import AuditEvent
from app.modules.finance import loans,loan_lab,ledger,advances
from app.modules.finance.models import Journal,Split
from app.modules.contributions import service as fund
from app.modules.operations import reminders
from test_identity import api,identity,post,login,client,verified
from test_workspace import pair,write
from test_finance import send,team
from test_loan_lab import REQUEST,DIRECT
from test_manual_finance import transfer
from test_advances import december


def voucher(c,uid,kind,amount,**extra):
    day=ledger.today().isoformat()
    html=c.get(f"/cash?member={uid}&day={day}")
    assert html.status_code==200
    token=re.search(f'name="kind" value="{kind}"\\s*>\\s*<input type="hidden" name="voucher" value="(\\w+)"',html.text)
    assert token
    return dict(member=uid,kind=kind,amount=amount,day=day,received="confirmed",
                voucher=token[1],remarks="Test cash",**extra)


def test_cash_monthly(api,team):
    p,c,uid,items=team
    assert c.get("/cash").status_code==403
    assert "Record Cash Payment" in p.get("/admin").text
    assert "Record Cash Payment" in p.get("/teampay").text
    assert f"/cash?member={uid}" in p.get("/cash?q=Person").text
    assert f"/cash?member={uid}" in p.get(f"/cash?q={uid}").text
    with transaction(api.state.engine) as db:
        key=next(r["id"] for r in fund.history(db,uid) if r["month"]==fund.month(ledger.now()))
        db.add(reminders.Delivery(recipient=uid,channel="email",obligation=key,event_key="due:fixture",
                                 scheduled=ledger.today(),due=ledger.now(),state="queued"))
    data=voucher(p,uid,"monthly","50.25",parts={str(key):"50.25"})
    send(c,"cash",403,**data)
    send(p,"cash",422,**dict(data,received="no"))
    send(p,"cash",409,**dict(data,amount="60"))
    send(p,"cash",409,**dict(data,amount="201",parts={str(key):"201"}))
    send(p,"cash",422,**dict(data,actor=uid))
    send(p,"cash",**data)
    send(p,"cash",409,**data)
    with transaction(api.state.engine) as db:
        assert db.scalar(select(reminders.Delivery).where(reminders.Delivery.obligation==key)).state=="queued"
        assert ledger.balances(db)["cash"]==5025
        audit=db.scalar(select(AuditEvent).where(AuditEvent.action=="cash.monthly"))
        assert audit.actor==1 and audit.changes["administrator"]=="Test Person"
    result=write(p,"sandbox/cash",**voucher(p,uid,"monthly","149.75",parts={str(key):"149.75"}))
    path=result.json()["next"]
    assert "Cash receipt" in p.get(path).text and c.get(path).status_code==403
    assert "Cash voucher" in c.get("/teampay").text and "Cash payment received" in c.get("/notifications").text
    activity=c.get("/history?method=CASH").text
    assert activity.count('class="pay-entry"')==2 and "149.75" in activity and "50.25" in activity
    annual=c.get("/register-year").text
    assert "Completed "+ledger.today().strftime("%d-%b-%Y") in annual and "2 transactions" in annual
    monthly=c.get("/payments").text
    assert monthly.count("Download receipt")==2 and "200.00 of" in monthly
    with transaction(api.state.engine) as db:
        assert db.scalar(select(reminders.Delivery).where(reminders.Delivery.obligation==key)).state=="cancelled"
        bal=ledger.balances(db)
        assert bal["available"]==bal["cash"]==20000 and bal["bank"]==0
        assert next(r for r in fund.history(db,uid) if r["id"]==key)["pending"]==0


def test_cash_advance(api,december,monkeypatch):
    p,c,uid,key,_=december
    with transaction(api.state.engine) as db:
        assert len(advances.options(db,db.get(ledger.User,uid)))==12
    months={str(key):"100",str(fund.following(key)):"200"}
    data=voucher(p,uid,"advance","300",parts=months)
    send(p,"cash",409,**dict(data,parts={str(key.replace(year=key.year+1)):"300"}))
    send(p,"cash",**data)
    send(p,"cash",409,**data)
    with transaction(api.state.engine) as db:
        bal=ledger.balances(db)
        assert bal["cash"]==30000 and bal["bank"]==bal["available"]==0
        at=datetime(key.year,1,1,6,tzinfo=UTC)
        monkeypatch.setattr(ledger,"now",lambda:at)
        fund.generate(db,at)
        assert db.scalar(select(Split)).method=="CASH advance"
        assert fund.history(db,uid)[0]["pending"]==10000
        assert ledger.balances(db)["available"]==10000
    activity=c.get("/history").text
    assert activity.count('class="pay-entry"')==1 and "Partially allocated" in activity
    assert "Partially allocated" in c.get(f"/payments?ay={key.year-1}&period=12").text
    assert "No advances" in c.get(f"/payments?ay={key.year}&period=1").text


def test_cash_loan_appointed(api,monkeypatch):
    p,c,uid=pair(api)
    staff=client(api)
    info=identity(3)
    sid=verified(api,staff,info)
    for action in ("approve","appoint"):
        assert post(p,f"admin/{sid}/{action}").status_code==200
    assert login(staff,info).status_code==200
    loan_lab.attach(api)
    send(c,"request",**REQUEST)
    send(p,"direct_approve",**DIRECT)
    fields=dict(target=1,member=uid,method="IMPS",amount=50000,day=str(ledger.today()),
                ref="123456789012",checked="confirmed",width=0,height=0)
    assert transfer(p,fields,b"").status_code==200
    at=ledger.now()+timedelta(days=10)
    monkeypatch.setattr(ledger,"now",lambda:at)
    for mode in ("interest","custom","full"):
        with transaction(api.state.loan_engine) as db:
            principal,interest=loans.outstanding(db,loan=1)
        amount={"interest":10,"custom":interest+5000,"full":principal+interest}[mode]
        data=voucher(staff,uid,"loan",f"{amount/100:.2f}",loan=1,mode=mode)
        result=write(staff,"sandbox/cash",**data)
        assert result.status_code==200
        assert "Simulated Cash receipt" in staff.get(result.json()["next"]).text
        send(staff,"cash",409,**data)
    with transaction(api.state.loan_engine) as db:
        assert loans.outstanding(db,loan=1)==(0,0)
        assert ledger.balances(db)["cash"]>50000
        assert db.scalar(select(Journal).where(Journal.kind=="repay")).actor==sid
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(Journal.id))
    assert "Simulated cash loan repayments" in p.get("/ledger").text


def test_cash_staff_stale_and_revoked(api,team):
    p,c,uid,_=team
    staff=client(api)
    info=identity(3)
    sid=verified(api,staff,info)
    for action in ("approve","appoint"):
        assert post(p,f"admin/{sid}/{action}").status_code==200
    assert login(staff,info).status_code==200
    with transaction(api.state.engine) as db:
        key=fund.history(db,uid)[0]["id"]
    staff_form=voucher(staff,uid,"monthly","10",parts={str(key):"10"})
    primary_form=voucher(p,uid,"monthly","10",parts={str(key):"10"})
    send(staff,"cash",409,**dict(staff_form,day=str(ledger.today()+timedelta(days=1))))
    send(staff,"cash",**staff_form)
    send(p,"cash",409,**primary_form)
    next_form=voucher(staff,uid,"monthly","10",parts={str(key):"10"})
    assert post(p,f"admin/{sid}/revoke").status_code==200
    send(staff,"cash",401,**next_form)
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["cash"]==1000


def test_member_cash_review(api,team):
    p,c,uid,_=team
    with transaction(api.state.engine) as db:
        key=next(r["id"] for r in fund.history(db,uid) if r["month"]==fund.month(ledger.now()))
    data=dict(kind="monthly",parts={str(key):"50"},day=str(ledger.today()),amount="50",recipient=1,remarks="Counter")
    direct=voucher(p,uid,"monthly","50",parts=data["parts"])
    send(c,"cash-submit",**data)
    send(c,"cash-submit",409,**data)
    send(p,"cash",409,**direct)
    assert "Pending Verification" in c.get("/teampay").text
    assert "Counter" in p.get("/admin").text
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["cash"]==0
    send(c,"cash-review",403,target=1,decision="approve",received="confirmed")
    send(p,"cash-review",409,target=1,decision="reject",reason=" ")
    send(p,"cash-review",target=1,decision="reject",reason="Not received")
    assert "Not received" in c.get("/notifications").text
    send(c,"cash-submit",**data)
    approve=dict(target=2,decision="approve",received="confirmed")
    send(p,"cash-review",409,target=2,decision="approve")
    send(p,"cash-review",**approve)
    send(p,"cash-review",409,**approve)
    send(c,"cash-submit",409,**data)
    send(p,"cash",409,**voucher(p,uid,"monthly","50",parts=data["parts"]))
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)["cash"]==5000
        assert next(r for r in fund.history(db,uid) if r["id"]==key)["pending"]==15000


def test_cash_register_transfer(api,december,monkeypatch):
    from app.modules.operations import reports
    p,c,uid,key,_=december
    day=str(ledger.today())
    send(c,"cash-submit",kind="advance",parts={str(key):"200"},amount="200",day=day,recipient=1)
    send(p,"cash-review",target=1,decision="approve",received="confirmed")
    for path in ("/payments","/history"):
        assert "Verified advance credits" in c.get(path).text
    assert "Advance credit" in c.get(f"/register-year?year={key.year}").text
    from io import BytesIO
    from zipfile import ZipFile
    with ZipFile(BytesIO(c.get(f"/api/v1/reports/register/xlsx?year={key.year}").content)) as book:
        assert b"Advance credit" in book.read("xl/worksheets/sheet1.xml")
    deposit=dict(rupees="120",receiver=1,day=day,checked="confirmed",ref="BANK-100")
    send(c,"deposit",403,**deposit)
    send(p,"deposit",409,**dict(deposit,receiver=9))
    send(p,"deposit",**deposit)
    transfer=p.get("/ledger?event=Cash+to+Bank+Transfer").text
    assert "Internal transfer" in transfer and "BANK-100" in transfer
    assert "Incoming" not in transfer.split('class="fund-table"')[1].split("</table>")[0]
    send(p,"deposit",409,**dict(deposit,rupees="10"))
    send(p,"deposit",409,**dict(deposit,ref="OTHER"))
    with transaction(api.state.engine) as db:
        assert reports.build(db,None,True,True,"cash",key.year-1,12)[-1][-1]==20000
        assert "Advance credit" in reports.build(db,db.get(ledger.User,uid),False,False,"register",key.year,1)[1][1]
        bal=ledger.balances(db)
        assert bal["cash"]==8000 and bal["bank"]==12000 and bal["available"]==0
        assert reports.build(db,None,True,True,"transfers",key.year-1,12)[1][3:5]==[-12000,12000]
        at=datetime(key.year,1,1,6,tzinfo=UTC)
        monkeypatch.setattr(ledger,"now",lambda:at)
        fund.generate(db,at)
        assert not fund.report(db,key.year,uid)["credits"]
        assert ledger.balances(db)["available"]==20000


def test_appointed_cash_and_proof(api,december):
    import json
    p,c,uid,key,_=december
    staff=client(api)
    info=identity(3)
    sid=verified(api,staff,info)
    for action in ("approve","appoint"):
        assert post(p,f"admin/{sid}/{action}").status_code==200
    assert login(staff,info).status_code==200
    day=str(ledger.today())
    send(c,"cash-submit",kind="advance",parts={str(key):"100"},amount="100",day=day,recipient=sid)
    assert "Pending Cash Payments" in staff.get("/admin").text
    send(staff,"cash-review",target=1,decision="approve",received="confirmed")
    fields=dict(rupees="100",receiver=1,day=day,checked="confirmed",ref="DEP-01",width=1,height=1)
    result=staff.post("/api/v1/sandbox/deposit",content=json.dumps(fields).encode()+b"\nrgba",
        headers={"X-CSRF-Token":staff.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"})
    assert result.status_code==200
    url="/api/v1/sandbox/deposit/2/proof"
    assert c.get(url).status_code==403
    assert staff.get(url).content.startswith(b"\x89PNG")
    assert "Cash to Bank Transfer" in p.get("/ledger").text
    with transaction(api.state.engine) as db:
        assert db.get(Journal,2).actor==sid
        assert db.scalar(select(AuditEvent).where(AuditEvent.action=="cash.approved")).actor==sid
