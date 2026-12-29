from io import BytesIO
from zipfile import ZipFile

from sqlalchemy import select

from app.db.engine import transaction
from app.modules.members import payments
from app.modules.operations.models import Batch
from test_finance import DAY, team, send, collect
from test_history import entries
from test_identity import api, client, identity, verified, post, login
from test_upi import APPROVE, CREDIT, PAYEE, PHOTO, upload
from test_workspace import pair, write


def test_private_multi_month_payment(api,team):
    p,c,uid,items=team
    send(p,"upi/configure",**PAYEE)
    assert upload(c,items).status_code==200
    assert "Reported amount only" in c.get("/payments?ay=&period=0").text
    send(p,"upi/approve",**APPROVE)
    view=c.get("/payments").text
    assert "This month" in view and "100.00" in view and "200.00" in view
    assert CREDIT["utr"] in view and PHOTO in view
    assert c.get(PHOTO).headers["cache-control"]=="no-store"
    url="/api/v1/member/receipts/1"
    receipt=c.get(url)
    assert receipt.text.count("Allocation")==2 and "attachment" in receipt.headers["content-disposition"]
    assert receipt.headers["cache-control"]=="no-store"
    path=f"/history?year={DAY[:4]}&period={int(DAY[5:7])}&method=UPI&status=Verified&q={CREDIT['utr']}"
    assert c.get(path).text.count('class="pay-entry"')==1
    assert "No matching transactions" in c.get(path+"&title=Refund").text
    assert "No matching transactions" in c.get("/history?year=&method=CASH").text
    other=client(api)
    data=identity(3)
    member=verified(api,other,data)
    assert post(p,f"admin/{member}/approve").status_code==200
    assert login(other,data).status_code==200
    for resource in (url,PHOTO):
        assert other.get(resource).status_code==404
    for page in ("/history","/payments"):
        assert CREDIT["utr"] not in other.get(page).text


def test_finalized_payments_and_exports(api):
    p,c,uid=pair(api)
    original=entries(uid)[:5]
    original[1]["reference"]="VOUCHER-A"
    assert write(p,"records/preview",rows=original).status_code==200
    assert "VOUCHER-A" not in c.get("/history").text
    with transaction(api.state.engine) as db:
        batch=db.scalar(select(Batch))
        data=dict(uid=batch.id,digest=batch.digest,verified="yes",confirmed_change=True,reauth=p.test_key)
    assert write(p,"records/confirm",**data).status_code==200
    cards=c.get("/payments?year=2025").text
    assert cards.count('class="pay-month"')==4 and cards.count("VOUCHER-A")==2
    assert "Partially paid" in cards and "IST" not in cards.split('class="pay-grid">')[1].split("</section>")[0]
    feed=c.get("/history?year=2025").text
    assert feed.count('class="pay-entry"')==4 and feed.count("VOUCHER-A")==1
    assert "Received" in feed and "Interest" in feed
    assert c.get("/history?title=Interest+payment").text.count('class="pay-entry"')==1
    report=c.get("/register-year?year=2025").text
    assert "Annual Reports" in report and "Collected ₹300.00" in report and "Pending ₹500.00" in report
    assert "VOUCHER-A" not in report and "Historical Contribution Register" not in report
    with ZipFile(BytesIO(c.get("/api/v1/reports/register/xlsx?year=2025").content)) as book:
        xml=book.read("xl/worksheets/sheet1.xml")
        assert b"02-Sep-2025" in xml and b"30000" in xml and b"Historical CASH" in xml and b"VOUCHER-A" not in xml
    pdf=c.get("/api/v1/reports/register/pdf?year=2025").content
    assert pdf.startswith(b"%PDF") and b"30000".hex().encode() in pdf


def test_statement_pagination():
    from datetime import date
    items=[payments.transaction(str(i),"collection",date(2025,9,1),100,"CASH") for i in range(23)]
    first=payments.timeline(items,{})
    second=payments.timeline(items,{"pg":"2"})
    assert first["more"] and not second["more"] and first["feed"]+second["feed"]==items


def test_refund_signed_once(api,team):
    p,c,uid,items=team
    collect(team)
    send(p,"refund",day=DAY,ref="RETURN",target=1,items=[items[0]],amount=10000,note="Correction")
    page=c.get("/history?title=Refund").text
    assert page.count('class="pay-entry"')==1 and "Received" in page and "RETURN" in page
    assert "Refunded" in c.get("/payments").text
    from app.modules.contributions import service as fund
    with transaction(api.state.engine) as db:
        assert fund.totals(fund.history(db,uid))["paid"]==10000
