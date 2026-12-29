from datetime import date
import pytest
from sqlalchemy import select,func
from app.db.engine import transaction
from app.modules.operations import history as h,documents
from app.modules.operations.history_web import spreadsheet
from app.modules.finance.models import Journal,Notice
from app.modules.operations.models import Batch,HistoricalRecord
from app.modules.identity.security import Denied
from test_identity import api
from test_workspace import pair,write


def entries(uid):
    common=dict(member=str(uid),day="2025-09-02")
    cash=dict(common,method="CASH")
    return [
        dict(common,kind="membership",source="M1",status="eligible",start="2025-09",rate="20000"),
        dict(cash,kind="contribution",source="C1",amount="30000",months="2025-09,2025-10",rate="20000"),
        dict(cash,kind="loan",source="L1",amount="10000",total_paid="6500",interest_rate="2",calculation="Monthly simple",status="partial"),
        dict(cash,kind="repayment",source="R1",original="L1",amount="5500",principal="5000",interest="500"),
        dict(cash,kind="repayment",source="R2",original="L1",amount="1000",principal="1000",interest="0"),
        dict(kind="donation",day="2025-09-03",source="D1",amount="500",method="UPI",donor="Anonymous",purpose="Support"),
        dict(kind="income",day="2025-09-04",source="I1",amount="700",method="UNKNOWN",category="Other",description="Event"),
        dict(kind="expense",day="2025-09-04",source="E1",amount="800",method="CASH",category="Food",description="Meal",responsible="Officer")]


def test_agreed_totals_and_reconciliation():
    rows=[]
    for item in entries(1)[:5]:
        if item["kind"]=="loan":
            item["agreed_interest"]="800"
        rows.append(h.prepare(item,rows,{1:{}},set()))
    totals=h.loan_totals(rows,rows[2])
    assert totals==dict(expected=10800,repaid=6000,principal=4000,total=6500,
                        interest=300,received=500,status="Partly repaid")
    with pytest.raises(Denied) as error:
        h.prepare(dict(entries(1)[3],source="R3",principal="",interest=""),rows,{1:{}},set())
    assert "reconciliation" in error.value.message
    rows[2]["agreed_interest"]=""
    assert h.loan_totals(rows,rows[2])["expected"] is None


def test_direct_loan_uses_linked_receipts(api):
    p,c,uid=pair(api)
    def post(rows):
        path=write(p,"records/preview",rows=rows).json()["next"]
        with transaction(api.state.engine) as db:
            b=db.get(Batch,int(path.split("=")[-1]))
            data=dict(uid=b.id,digest=b.digest,verified="yes")
        assert write(p,"records/confirm",**data).status_code==200
    post(entries(uid)[:2])
    loan=dict(kind="loan",member=str(uid),day="2025-09-03",amount="100",interest_rate="2",
              maturity="2025-12-03",method="CASH")
    def save(client,row):
        return write(client,"records/loan",currency="INR",rows=[row])
    assert save(c,loan).status_code==403
    assert save(p,dict(loan,kind="reverse")).status_code==422
    assert save(p,dict(loan,total_paid="25")).status_code==422
    assert save(p,dict(loan,interest_rate="")).status_code==422
    response=save(p,loan)
    assert response.status_code==200
    assert "saved and finalized successfully" in p.get(response.json()["next"]).text
    assert save(p,loan).status_code>=400
    with transaction(api.state.engine) as db:
        rows=h.records(db,db.get(h.User,1),True)
        saved=next(r for r in rows if r["kind"]=="loan")
        totals=h.loan_totals(rows,saved)
        assert totals["expected"] is None and totals["total"]==0
        assert db.scalar(select(func.count()).select_from(Journal))==2
    receipt=dict(kind="repayment",source="LINK",member=str(uid),day="2025-09-05",
                 original=saved["source"],method="CASH",amount="3000",principal="2800",interest="200")
    post([receipt])
    with transaction(api.state.engine) as db:
        rows=h.records(db,db.get(h.User,1),True)
        totals=h.loan_totals(rows,saved)
        assert (totals["total"],totals["received"],totals["principal"])==(3000,200,7200)
        assert db.scalar(select(func.count()).select_from(Journal))==3
        zero=h.prepare(dict(loan,interest_rate="0.00",source="ZERO"),rows,{uid:{}},set())
        assert zero["agreed_interest"]==0


def test_actual_paid_posts_once(api):
    from app.modules.operations import reports
    p,c,uid=pair(api)
    page=p.get("/records?tab=loan").text
    assert "data-save-loan" in page and "Rate of Interest (%)" in page
    for key in ("total_paid","calculation","agreed_interest"):
        assert f'name="{key}"' not in page
    assert "Enter the actual total received" not in page
    rows=entries(uid)[:3]
    loan=rows[-1]
    loan.update(agreed_interest="800",paid_day="2025-09-04",paid_method="CASH",interest="500")
    assert write(c,"records/preview",rows=rows).status_code==403
    result=write(p,"records/preview",rows=rows)
    view=p.get(result.json()["next"]).text
    assert "Total Paid · ₹65.00" in view and "Expected repayment · ₹108.00" in view
    with transaction(api.state.engine) as db:
        user=db.get(h.User,1)
        b=db.scalar(select(Batch))
        h.confirm(db,user,b.id,b.digest)
        assert db.scalar(select(func.count()).select_from(Journal))==3
        balances=h.ledger.balances(db)
        assert (balances["cash"],balances["principal"],balances["interest"])==(26500,4000,-500)
        report=reports.build(db,user,True,True,"loans",2025,0)[1]
        assert report[2:4]==[4000,300] and report[-3:]==[6500,6000,500]
        assert reports.build(db,user,True,True,"cash",2025,0)[-1][-1]==6500
        assert h.validate(db,user,rows)["errors"]
    assert "Actual received ₹65.00" in c.get("/loans").text
    with transaction(api.state.engine) as db:
        user=db.get(h.User,1)
        receipt=next(x for x in h.records(db,user,True) if x["kind"]=="repayment")
        bid=h.stage(db,user,[dict(kind="reverse",source="CORR",day="2025-09-05",
                                  original=receipt["source"],reason="Incorrect receipt")])
        h.confirm(db,user,bid,db.get(Batch,bid).digest)
        assert reports.build(db,user,True,True,"cash",2025,0)[-1][-1]==0
        assert reports.build(db,user,True,True,"loans",2025,0)[1][-3:]==[0,0,0]


def test_total_paid_reconciliation():
    rows=entries(1)
    loan=rows[2]
    assert h.loan_payment(loan,rows) is None
    assert h.loan_payment(dict(loan,total_paid=""),rows) is None
    with pytest.raises(Denied):
        h.loan_payment(dict(loan,total_paid="6501"),rows)
    assert h.loan_payment(dict(loan,total_paid="0"),[]) is None
    loan.update(agreed_interest="800",paid_day="2025-09-04",paid_method="CASH")
    with pytest.raises(Denied):
        h.loan_payment(loan,[])
    with pytest.raises(Denied):
        h.loan_payment(dict(loan,principal="6000",interest="501"),[])
    full=h.loan_payment(dict(loan,total_paid="10800"),[])
    assert (full["principal"],full["interest"])==("10000","800")


def test_manual_history_without_proof(api):
    from app.modules.audit.models import AuditEvent
    p,_,uid=pair(api)
    rows=entries(uid)
    for row,method in zip(rows[1:],["UPI","BANK_TRANSFER","UPI","CASH","UPI","BANK_TRANSFER","BANK_TRANSFER"]):
        row["method"]=method
    path=write(p,"records/preview",rows=rows).json()["next"]
    assert "Draft saved for review" in p.get(path).text
    with transaction(api.state.engine) as db:
        batch=db.scalar(select(Batch))
        owner=batch.submitted_by
        data=dict(uid=batch.id,digest=batch.digest,verified="yes")
        assert not db.scalar(select(Journal))
    result=write(p,"records/confirm",**data)
    assert result.status_code==200
    assert write(p,"records/confirm",**data).status_code>=400
    with transaction(api.state.engine) as db:
        events=list(db.scalars(select(AuditEvent).where(AuditEvent.request_key.like("history:%"))))
        assert len(events)==len(rows)
        assert all(e.actor==owner and e.occurred_at and e.changes["business_date"] for e in events)
        assert db.scalar(select(func.count()).select_from(Journal))==7


def test_mixed_reversal_still_requires_password(api):
    p,c,uid=pair(api)
    def draft(rows):
        url=write(p,"records/preview",currency="INR",rows=rows).json()["next"]
        with transaction(api.state.engine) as db:
            b=db.get(Batch,int(url.split("=")[-1]))
            data=dict(uid=b.id,digest=b.digest,verified="yes")
            source=h.archive.read(db,b)["history"][0]["source"]
        return data,source,p.get(url).text

    donation=dict(kind="donation",day="2025-09-03",amount="25",method="CASH",
                  donor="Anonymous",purpose="Support")
    data,source,page=draft([donation])
    assert "data-final" in page and "data-reversal" not in page
    assert write(p,"records/confirm",**data).status_code==200
    undo=dict(kind="reverse",day="2025-09-05",original=source,reason="Correct amount")
    data,_,page=draft([dict(donation,amount="30"),undo])
    assert "data-reversal" in page
    assert write(c,"records/confirm",**data).status_code==403
    assert write(p,"records/confirm",**data).status_code==403
    assert write(p,"records/confirm",**data,confirmed_change=True,reauth="incorrect").status_code==403
    with transaction(api.state.engine) as db:
        assert h.ledger.balances(db)["cash"]==2500
    assert write(p,"records/confirm",**data,confirmed_change=True,reauth=p.test_key).status_code==200
    with transaction(api.state.engine) as db:
        assert h.ledger.balances(db)["cash"]==3000


def test_review(api):
    p,c,uid=pair(api)
    rows=entries(uid)
    rows[6]["method"]="BANK_TRANSFER"
    for path in ("/records","/donations","/api/v1/records/template/loan","/api/v1/records/export/pdf"):
        assert c.get(path).status_code==403
        assert p.get(path).status_code==200
    assert write(c,"records/preview",rows=rows).status_code==403
    result=write(p,"records/preview",rows=rows)
    assert result.status_code==200,result.text
    preview=p.get(result.json()["next"])
    assert preview.status_code==200
    with transaction(api.state.engine) as db:
        batch=db.scalar(select(Batch))
        assert not h.archive.read(db,batch)["preview"]["errors"]
        data=dict(uid=batch.id,digest=batch.digest,verified="yes")
        assert not db.scalar(select(Journal))
    assert write(c,"records/confirm",**data).status_code==403
    assert write(p,"records/confirm",**data).status_code==200
    assert write(p,"records/confirm",**data).status_code>=400
    with transaction(api.state.engine) as db:
        balances=h.ledger.balances(db)
        assert balances["cash"]==25700 and balances["bank"]==1200
        assert balances["principal"]==4000 and balances["interest"]==-500
        assert db.scalar(select(func.count()).select_from(HistoricalRecord))==8
        assert not db.scalar(select(Notice))
    assert "My membership history" in c.get("/history").text
    selected=p.get(f"/history?person_id={uid}&year=2025").text
    assert "Historical contribution" in selected and "Anonymous" not in selected
    assert "02 September 2025" in p.get(f"/payments?person_id={uid}&year=2025").text
    assert "Anonymous" in p.get("/ledger?year=2025&event=History+Donation").text
    assert "Member since: 02 September 2025" in c.get("/member").text
    assert "Anonymous" not in c.get("/history").text
    summary=c.get("/member").text.split('class="tiles">')[1].split("</div>")[0]
    assert "Anonymous" not in summary and all(x in summary for x in ["5.00","7.00","12.00"])
    loans=c.get("/loans").text
    assert "Historical loans" in loans and 'max="10000" value="6000"' in loans
    assert "Not assessed" in loans and "Interest received" in loans and "5.00" in loans
    assert "02-Sep-2025" in c.get("/register-year?year=2025").text
    for tab in list(h.FIELDS)+["audit","reconcile"]:
        assert p.get("/records?tab="+tab).status_code==200
    assert c.get("/register-year?year=2025").status_code==200


def test_inactive_period_and_split_month():
    membership,paid=entries(2)[:2]
    membership.update(end="2025-11-15")
    with pytest.raises(Denied):
        h.prepare(membership,[],{2:True},set())
    rows=[h.prepare(dict(membership,last="2025-10"),[],{2:True},set())]
    for source,amount in (("A","1500"),("B","2500")):
        rows.append(h.prepare(dict(paid,source=source,amount=amount,months="2025-09"),rows,{2:True},set()))
    assert h.register(rows,2)=={"2025-09":dict(due=20000,paid=4000),"2025-10":dict(due=20000,paid=0)}
    for month in ("2025-08","2025-11"):
        with pytest.raises(Denied):
            h.prepare(dict(paid,months=month,amount="100"),rows,{2:True},set())


def test_allocations():
    rows=[]
    for raw in entries(2)[:5]:
        rows.append(h.prepare(raw,rows,{2:True},set()))
    assert h.register(rows,2)["2025-10"]==dict(due=20000,paid=10000)
    assert h.outstanding(rows,rows[2])==4000
    for raw in (entries(2)[1],dict(entries(2)[3],source="X",principal="7000"),
                dict(entries(2)[1],source="Y",months="2027-01"),entries(2)[6]):
        with pytest.raises(Denied):
            h.prepare(raw,rows,{2:True},set())
    with pytest.raises(Denied):
        h.prepare(entries(2)[0],[],{},set())


@pytest.mark.parametrize("kind",h.FIELDS)
def test_templates(kind):
    header=h.FIELDS[kind]
    assert spreadsheet(documents.excel([header,["ABC"]]),kind)[0]["source"]=="ABC"



def test_legacy_import_review():
    sheet=[["Member name","2025-09","2025-10"],["Member A","02/03/25",""],["Total","20000",0]]
    rows=spreadsheet(documents.excel(sheet),"contribution")
    assert len(rows)==1 and rows[0]["day"]=="02/03/25" and not rows[0]["member"]
    assert rows[0]["monthly_total"]=="20000"
    loans=spreadsheet(documents.excel([["Borrower","Loan date","Return date","Note 1","Note 2"],
        ["A","2025-10-01","2025-12-01","partial","pending"]]),"loan")
    assert "partial" in loans[0]["evidence"] and "pending" in loans[0]["evidence"]
    assert "status" not in loans[0]


def test_corrections_and_failure_rollback(api,monkeypatch):
    p,c,uid=pair(api)
    with transaction(api.state.engine) as db:
        user=db.get(h.User,1)
        def submit(rows):
            bid=h.stage(db,user,rows)
            batch=db.get(Batch,bid)
            assert not h.archive.read(db,batch)["preview"]["errors"]
            h.confirm(db,user,bid,batch.digest)
        member,payment=entries(uid)[:2]
        submit([member,dict(payment,method="UNKNOWN")])
        assert h.ledger.balances(db)["available"]==0
        submit([dict(kind="allocate",source="A1",original="C1",day="2025-10-02",method="CASH",reason="Verified")])
        assert h.ledger.balances(db)["cash"]==30000
        submit([dict(member,source="M2",replaces="M1",reason="Correct exit",end="2025-11-01",last="2025-10")])
        assert not h.fund.cycle_eligible(db,uid,date(2027,1,1))
        submit([dict(kind="reverse",source="R1",original="A1",day="2025-10-03",reason="Wrong asset")])
        assert h.ledger.balances(db)["cash"]==0
        assert len(h.records(db,user,True))==6
    with pytest.raises(RuntimeError):
        with transaction(api.state.engine) as db:
            user=db.get(h.User,1)
            rows=[entries(uid)[5],dict(entries(uid)[5],source="D2",amount="900")]
            old=h.ledger.post
            def fail(*args,**kwargs):
                if args[3]=="history:D2":
                    raise RuntimeError("synthetic failure")
                return old(*args,**kwargs)
            monkeypatch.setattr(h.ledger,"post",fail)
            submit(rows)
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(Journal).where(Journal.event_key=="history:D1"))
        assert h.ledger.balances(db)["bank"]==0


def test_opening_and_eligibility():
    start=dict(kind="opening",amount="1200",source="OPEN",method="CASH",reason="Pre-history",day="2025-09-01")
    row=h.prepare(start,[],{},set())
    assert row["lines"]=={"cash":1200,"opening":-1200}
    with pytest.raises(Denied):
        h.prepare(dict(start,source="OPEN2"),[row],{},set())
    with pytest.raises(Denied):
        h.prepare(dict(entries(1)[0],end="2025-10-01"),[],{1:True},set())


def test_no_reallocation_and_no_double_eligibility():
    first=h.prepare(dict(entries(1)[0],last="2025-10",end="2025-10-03"),[],{1:True},set())
    with pytest.raises(Denied):
        h.prepare(dict(entries(1)[0],source="M2",day="2025-10-05",start="2025-10"),[first],{1:True},set())
    payment=h.prepare(dict(entries(1)[1],method="UNKNOWN"),[first],{1:True},set())
    raw=dict(kind="allocate",source="A1",day="2025-10-04",method="CASH",original="C1",reason="Voucher")
    allocation=h.prepare(raw,[first,payment],{1:True},set())
    with pytest.raises(Denied):
        h.prepare(dict(raw,source="A2",original="A1"),[first,payment,allocation],{1:True},set())



def test_unrestricted_income_net_of_corrections(api):
    _,c,uid=pair(api)
    with transaction(api.state.engine) as db:
        user=db.get(h.User,1)
        donation,income=entries(uid)[5:7]
        income.update(method="CASH")
        bid=h.stage(db,user,[donation,income])
        assert h.ledger.balances(db)["available"]==0
        h.confirm(db,user,bid,db.get(Batch,bid).digest)
        balances=h.ledger.balances(db)
        assert (balances["cash"],balances["bank"],balances["available"])==(700,500,1200)
        assert balances["contributions"]==0
        assert h.validate(db,user,[donation])["errors"]
        assert h.validate(db,user,[dict(donation,source="DUP")])["errors"]
        reverse=dict(kind="reverse",day="2025-10-05",source="UNDO",original="D1",reason="Wrong method")
        corrected=dict(donation,source="D2",method="CASH")
        bid=h.stage(db,user,[reverse,corrected])
        h.confirm(db,user,bid,db.get(Batch,bid).digest)
        balances=h.ledger.balances(db)
        assert (balances["bank"],balances["cash"],balances["available"])==(0,1200,1200)
        assert balances["donations"]==-500 and balances["other_income"]==-700
    grid=c.get("/member").text.split('class="tiles">')[1].split("</div>")[0]
    for label in ("Cash in hand","Combined Additional Income","Available balance"):
        assert "12.00" in grid.split(label,1)[1].split("</article>",1)[0]
    assert "Anonymous" not in grid
