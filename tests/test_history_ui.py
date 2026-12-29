from datetime import UTC, datetime
from sqlalchemy import select
from app.db.engine import transaction
from app.modules.operations import history as h, history_display as ui, documents
from app.modules.operations.models import Batch
from app.modules.finance.models import Journal
from test_identity import api
from test_workspace import pair, write


def test_rupees_and_ist():
    assert ui.amount("100000.01")=="10000001"
    assert ui.money(10000001)=="₹1,00,000.01"
    assert ui.rupees("501")=="5.01"
    assert ui.indian(datetime(2026,12,31,20,tzinfo=UTC))=="01 Jan 2027, 01:30 AM IST"
    for value in ["1.001","1e7","-10","NaN"]:
        assert ui.amount(value).startswith("invalid:")


def test_new_grid_and_preview(api):
    p,c,uid=pair(api)
    form=p.get("/records").text
    assert "data-member-picker" in form and "Review eligibility and periods" not in form
    assert "Notes &amp; supporting documents" not in form
    assert c.get("/records").status_code==403
    member=dict(kind="membership",member=str(uid),day="2025-09-01",start="2025-09",status="eligible",rate="200")
    def preview(rows):
        result=write(p,"records/preview",currency="INR",rows=rows)
        assert result.status_code==200
        return result.json()["next"]
    def confirm(url):
        with transaction(api.state.engine) as db:
            batch=db.get(Batch,int(url.split("=")[-1]))
            data=dict(uid=batch.id,digest=batch.digest,verified="yes")
        assert p.post("/api/v1/records/confirm",json=data).status_code==403
        assert write(p,"records/confirm",**data).status_code==200
    confirm(preview([member]))
    assert "data-cell" in p.get("/records?tab=contribution&year=2025").text
    view=p.get(f"/records?tab=contribution&year=2025&uid={uid}").text
    assert view.count("data-month-add=")==12 and "Before history" in view
    assert 'data-month-add="2025-09" data-rate="200.00"' in view
    rows=[dict(kind="contribution",member=str(uid),months=m,day="2025-09-02",amount="105.09",rate="200",method="CASH")
          for m in ("2025-09","2025-10")]
    path=preview(rows)
    assert preview(rows)==path
    page=p.get(path).text
    assert "₹210.18" in page and "paise" not in page and "10509" not in page
    confirm(path)
    assert "Total paid ₹210.18" in p.get(f"/records?tab=contribution&year=2025&uid={uid}").text
    assert "already exists" in p.get(preview(rows)).text
    with transaction(api.state.engine) as db:
        assert list(db.scalars(select(Journal.amount)))==[10509,10509]
    assert 'name="source"' not in p.get("/records?tab=repayment").text
    assert 'select name="original"' in p.get("/records?tab=reconcile&action=reverse").text


def test_january_membership_warning_and_historical_dates(api):
    p,c,uid=pair(api)
    url=f"/records?tab=contribution&year=2026&uid={uid}"
    def january():
        return p.get(url).text.split('data-receipts="2026-01"')[1].split("</template>")[0]
    assert "No historical membership" in january()
    assert 'href="#inline-membership"' in january()
    assert "Save Membership" in p.get(url).text
    assert c.get(url).status_code==403
    def preview(row):
        path=write(p,"records/preview",currency="INR",rows=[row]).json()["next"]
        with transaction(api.state.engine) as db:
            batch=db.get(Batch,int(path.split("=")[-1]))
            return dict(uid=batch.id,digest=batch.digest,verified="yes")
    member=dict(kind="membership",member=str(uid),day="2026-02-01",status="eligible",start="2026-02",rate="200")
    payment=dict(kind="contribution",member=str(uid),day="2026-01-15",months="2026-01",
                 rate="200",amount="75",method="CASH")
    assert write(p,"records/confirm",**preview(member)).status_code==200
    assert "Outside the recorded membership period" in january()
    assert f"tab=membership&amp;uid={uid}" in january()
    assert write(p,"records/confirm",**preview(payment)).status_code!=200
    corrected=dict(member,day="2026-01-10",start="2026-01",reason="Verified joining date",
                   replaces=ui.normalize([member],inr=True)[0]["source"])
    assert write(p,"records/confirm",**preview(corrected)).status_code==200
    assert 'role="status"' not in january()
    assert write(p,"records/confirm",**preview(dict(payment,day="2026-01-09"))).status_code!=200
    confirm=preview(payment)
    finalized=write(p,"records/confirm",**confirm).json()["next"]
    assert "saved and finalized successfully" in p.get(finalized).text
    assert "15 Jan 2026" in january()
    assert write(p,"records/confirm",**confirm).status_code!=200
    with transaction(api.state.engine) as db:
        assert list(db.scalars(select(Journal.amount)))==[7500]


def test_direct_membership_and_conflict(api):
    p,c,uid=pair(api)
    path="records/membership"
    fields=dict(member=str(uid),day="2026-01-03",status="active",previous="")
    assert write(c,path,**fields).status_code==403
    assert p.post("/api/v1/"+path,json=fields).status_code==403
    assert write(p,path,**fields,rate="1").status_code==422
    saved=write(p,path,**fields)
    assert saved.status_code==200
    assert "Membership saved successfully" in p.get(saved.json()["next"]).text
    assert "03 January 2026" in c.get("/profile").text
    assert write(p,path,**fields).status_code==422
    calendar=p.get(f"/records?tab=contribution&uid={uid}&year=2026").text
    assert 'data-month-add="2026-01" data-rate="200.00"' in calendar
    with transaction(api.state.engine) as db:
        batch=db.scalar(select(Batch))
        assert batch.confirmed_at and not db.scalar(select(Journal))
        fields["previous"]=h.archive.read(db,batch)["history"][0]["source"]
    payment=dict(kind="contribution",member=str(uid),day="2026-01-05",months="2026-01",
                 rate="200",amount="45",method="CASH")
    draft=write(p,"records/preview",currency="INR",rows=[payment]).json()["next"]
    with transaction(api.state.engine) as db:
        batch=db.get(Batch,int(draft.split("=")[-1]))
        confirm=dict(uid=batch.id,digest=batch.digest,verified="yes")
    assert write(p,"records/confirm",**confirm).status_code==200
    conflict=write(p,path,**dict(fields,day="2026-01-06"))
    assert conflict.status_code==422 and "05 Jan 2026" in conflict.json()["message"]
    assert write(p,path,**dict(fields,status="inactive")).status_code==200
    assert "Non-active" in c.get("/profile").text
    with transaction(api.state.engine) as db:
        assert list(db.scalars(select(Journal.amount)))==[4500]
        assert all(b.confirmed_at for b in db.scalars(select(Batch)))


def test_protected_files(api,tmp_path):
    api.state.engine.history_evidence=tmp_path
    p,c,uid=pair(api)
    def upload(client,raw,mime="application/pdf",query=""):
        return client.post("/api/v1/records/evidence"+query,content=raw,headers={
          "content-type":mime,"X-CSRF-Token":client.cookies["__Host-csrf"]})
    pdf=documents.pdf("Synthetic",[["Receipt"],["Example"]])
    assert upload(c,pdf).status_code==403
    assert upload(p,pdf+b"<script>").status_code==422
    assert upload(p,pdf.replace(b"/Page ",b"/JavaScript ")).status_code==422
    assert upload(p,b"oops","image/jpeg").status_code==415
    assert upload(p,b"1234","application/octet-stream","?width=1&height=1").status_code==200
    key=upload(p,pdf).json()["attachment"]
    assert pdf not in (tmp_path/key).read_bytes()
    url="/api/v1/records/evidence/"+key
    assert p.get(url).status_code==403
    donation=dict(kind="donation",day="2025-09-10",amount="200.50",method="CASH",donor="Anonymous",
                  purpose="Support",attachment=key)
    path=write(p,"records/preview",currency="INR",rows=[donation]).json()["next"]
    query=path[path.index("?"):]
    assert c.get(url+query).status_code==403
    response=p.get(url+query)
    assert response.content==pdf and "attachment" in response.headers["content-disposition"]
    with transaction(api.state.engine) as db:
        batch=db.get(Batch,int(query.split("=")[-1]))
        data=dict(uid=batch.id,digest=batch.digest,verified="yes")
    assert write(p,"records/confirm",**data).status_code==200
    assert p.get(url).content==pdf and c.get(url).status_code==403


def test_excel_rupee_roundtrip(api):
    p,_,_=pair(api)
    header=documents.read_book(p.get("/api/v1/records/template/donation").content,width=26)[0]
    assert "Amount (INR)" in header and "source" not in header
    values={"Amount (INR)":"123.45","Date":"2025-10-11","Donor name":"Anonymous",
            "Payment method":"CASH","Donation purpose":"Example"}
    raw=documents.excel([header,[values.get(k,"") for k in header]])
    def upload():
        return p.post("/api/v1/records/import/donation",content=raw,headers={
            "content-type":documents.MIME+"sheet","X-CSRF-Token":p.cookies["__Host-csrf"]}).json()["next"]
    path=upload()
    assert upload()==path
    assert "₹123.45" in p.get(path).text


def test_historical_saves_and_profile(api):
    p,c,uid=pair(api)

    def save(row):
        response=write(p,"records/preview",currency="INR",rows=[row])
        path=response.json()["next"]
        with transaction(api.state.engine) as db:
            batch=db.get(Batch,int(path.split("=")[-1]))
            confirm=dict(uid=batch.id,digest=batch.digest,verified="yes")
        return path,confirm

    member=dict(kind="membership",member=str(uid),day="2025-09-02",status="eligible",start="2025-09",rate="200")
    path,confirm=save(member)
    assert write(c,"records/preview",currency="INR",rows=[member]).status_code==403
    assert write(p,"records/confirm",**confirm).status_code==200
    assert "02 September 2025" in c.get("/profile").text
    src=ui.normalize([member],inr=True)[0]["source"]
    _,confirm=save(dict(member,replaces=src,day="2025-09-01",reason="Verified date",
                        end="2025-11-28",last="2025-11"))
    view=p.get(write(p,"records/confirm",**confirm).json()["next"]).text
    assert 'data-day="2025-09-01"' in view and 'data-end="2025-11-28"' in view
    profile=c.get("/profile").text
    assert "01 September 2025" in profile and "Non-active" in profile
    for amount,day in (("80","03"),("120","04")):
        _,confirm=save(dict(kind="contribution",member=str(uid),day="2025-09-"+day,months="2025-09",
                            rate="200",amount=amount,method="CASH"))
        card=p.get(write(p,"records/confirm",**confirm).json()["next"]).text
        assert ('data-state="partial"' if day=="03" else 'data-state="paid"') in card
    receipts=card.split('data-receipts="2025-09"')[1].split("</template>")[0]
    assert "03 Sep 2025" in receipts and "04 Sep 2025" in receipts
    assert write(p,"records/confirm",**confirm).status_code!=200
    for kind in ("loan","repayment"):
        form=p.get("/records?tab="+kind).text
        assert form.count("formnovalidate>Save")==(2 if kind=="loan" else 3)
        assert "Original agreement" not in form and "Actual repayment" not in form
        path,confirm=save(dict(kind=kind,member=str(uid),remarks="Draft text"))
        assert "Draft text" in p.get(path).text and c.get(path).status_code==403
        assert write(p,"records/confirm",**confirm).status_code!=200
    loan=dict(kind="loan",member=str(uid),day="2025-09-05",amount="100",method="CASH",
              interest_rate="2",calculation="Monthly simple",total_paid="50")
    path,confirm=save(loan)
    assert "Enter receipts in Repayments" in p.get(path).text
    assert "Draft loan 1" in p.get(path+"&receipts=1").text
    assert write(p,"records/confirm",**confirm).status_code!=200
    _,confirm=save(dict(loan,total_paid="0"))
    assert write(p,"records/confirm",**confirm).status_code==200
    with transaction(api.state.engine) as db:
        assert list(db.scalars(select(Journal.amount).order_by(Journal.id)))==[8000,12000,10000]
