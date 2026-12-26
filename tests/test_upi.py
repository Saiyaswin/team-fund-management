import json
from sqlalchemy import select
from app.db.engine import transaction
from app.modules.finance import ledger, upi
from app.modules.finance.models import Journal, Entry
from app.modules.operations.models import Delivery
from app.modules.contributions.service import history
from test_identity import api, client, verified, identity, login, post
from test_finance import team, send, DAY, DEST

PAYEE=dict(name="Test Fund",vpa="fund@example")
CREDIT=dict(utr="012345678901",day=DAY,amount=20000)
APPROVE=dict(utr=CREDIT["utr"],target=1,checked="confirmed")
PHOTO="/api/v1/sandbox/upi/1/screenshot"


def test_qr_authorization_and_encoding(api,team,monkeypatch):
    p,c,_,_=team
    send(p,"upi/configure",name="A & B",vpa="fund@example")
    assert 'id="upi-qr"' not in c.get("/teampay").text
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    page=c.get("/teampay").text
    assert 'id="upi-qr"' in page
    assert "Preview UPI QR" not in page
    assert 'data-intent="upi://pay?pa=fund%40example&amp;pn=A%20%26%20B&amp;cu=INR"' in page
    send(p,"upi/configure",**PAYEE)
    assert 'id="upi-qr"' not in c.get("/teampay").text
    assert "Preview UPI QR" not in p.get("/teampay").text


def test_enabled_without_cycle(api,monkeypatch):
    from test_workspace import pair
    p,c,_=pair(api)
    send(p,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    for viewer in (p,c):
        page=viewer.get("/teampay").text
        assert "Direct UPI enabled" in page and "Payments disabled" not in page
        assert "await policy approval" in page and 'id="upi-qr"' not in page
        assert ("Review the first contribution cycle" in page)==(viewer is p)
        assert ("Preview UPI QR" in page)==(viewer is p)
        assert ("upi://pay?" in page)==(viewer is p)
    page=p.get("/teampay").text
    assert "QR preview — do not complete payment" in page
    assert 'data-intent="upi://pay?pa=fund%40example&amp;pn=Test%20Fund&amp;cu=INR&amp;am=200.00"' in page
    other,data=client(api),identity(3)
    uid=verified(api,other,data)
    assert post(p,f"admin/{uid}/approve").status_code==200
    assert post(p,f"admin/{uid}/appoint").status_code==200
    assert login(other,data).status_code==200
    page=other.get("/teampay")
    assert page.status_code==200 and "upi://pay?" not in page.text
    with transaction(api.state.engine) as db:
        assert not history(db,None)
        for model in (upi.Order,upi.Submission,Journal,Entry):
            assert db.scalar(select(model.id)) is None


def upload(c,items,raw=b"rgba",**overrides):
    meta=dict(CREDIT,items=items,receiver=1,width=1,height=1)
    meta.update(overrides)
    return c.post("/api/v1/sandbox/upi/submit",content=json.dumps(meta).encode()+b"\n"+raw,
                  headers={"X-CSRF-Token":c.cookies["__Host-csrf"],"Content-Type":"application/octet-stream"})


def test_manual_review(api,team):
    p,c,uid,items=team
    send(c,"upi/configure",403,**PAYEE)
    send(p,"upi/configure",**PAYEE)
    page=c.get("/teampay").text
    assert "fund@example" in page and "upi://pay" not in page and "upi-proof" in page
    assert upload(c,items,raw=b"<svg>").status_code==409
    assert upload(c,[items[0]]*2).status_code==409
    assert upload(c,items).status_code==200
    assert upload(c,items).status_code==409
    assert upload(c,items,utr="123456789012").status_code==409
    assert "Pending Verification" in p.get("/teampay").text
    assert c.get(PHOTO).content.startswith(b"\x89PNG")
    send(c,"upi/approve",403,**APPROVE)
    send(p,"verify",409,link=1,amount=20000,ref="BYPASS",day=DAY,checked="confirmed",destination=DEST)
    page=p.get("/teampay").text
    form=page.split('action="/api/v1/sandbox/upi/approve"')[1].split("</form>")[0]
    assert "Test Person" in page and "Contribution month" in page and "₹200.00" in page
    assert f'src="{PHOTO}"' in page and "Verified UTR" in form
    assert all(f'name="{field}"' not in form for field in ("amount","day","vpa","reason","reviewer"))
    send(p,"upi/approve",409,**dict(APPROVE,utr="111111111111"))
    send(p,"upi/approve",422,target=1,utr=APPROVE["utr"])
    send(p,"upi/reject",422,target=1,reason="  ")
    for field in ("amount","day","reviewer","reviewed_at","name","reason"):
        send(p,"upi/approve",422,**APPROVE,**{field:"forged"})
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(Journal))
        assert db.get(upi.Submission,1).screenshot[:4]!=b"\x89PNG"
    send(p,"upi/configure",name="Replacement",vpa="new@example")
    send(p,"upi/approve",422,**dict(APPROVE,vpa="new@example"))
    send(p,"upi/approve",**APPROVE)
    send(p,"upi/approve",409,**APPROVE)
    assert "Receipt TF-1" in c.get("/teampay").text
    with transaction(api.state.engine) as db:
        assert db.scalar(select(Entry)).matched
        assert ledger.balances(db)["bank"]==20000
        assert [r["pending"] for r in history(db,uid)]==[10000,10000]
        assert db.scalar(select(Delivery)).state=="queued"
        event=db.scalar(select(upi.AuditEvent).where(upi.AuditEvent.action=="upi.approved"))
        row=db.get(upi.Submission,1)
        assert event.actor==row.reviewer==event.changes["reviewer_id"]==1
        assert event.changes["reviewer_name"]=="Test Person"
        assert event.occurred_at==row.reviewed_at and event.changes["bank_credit_confirmed"]


def test_review_scope(api,team):
    p,c,uid,items=team
    send(p,"upi/configure",**PAYEE)
    assert upload(c,items).status_code==200
    other=client(api)
    data=identity(3)
    mid=verified(api,other,data)
    assert post(p,f"admin/{mid}/approve").status_code==200
    assert login(other,data).status_code==200
    assert other.get(PHOTO).status_code==404
    assert CREDIT["utr"] not in other.get("/teampay").text
    assert post(p,f"admin/{mid}/appoint").status_code==200
    assert login(other,data).status_code==200
    assert other.get(PHOTO).status_code==200
    send(other,"upi/configure",403,**PAYEE)
    send(other,"upi/reject",target=1,reason="Credit missing")
    assert "Credit missing" in c.get("/teampay").text
    send(p,"upi/approve",409,**APPROVE)
    assert upload(c,items).status_code==409
    assert upload(c,items,utr="123456789012").status_code==200
    send(other,"upi/approve",**dict(APPROVE,target=2,utr="123456789012"))


def test_cash_settled_while_pending(api,team):
    p,c,uid,items=team
    send(p,"upi/configure",**PAYEE)
    assert upload(c,items).status_code==200
    send(p,"order",member=uid,ref="CASH01",method="CASH",items=[dict(items[0],amount=20000)],amount=20000)
    send(p,"verify",link=2,amount=20000,ref="CASH02",day=DAY,checked="confirmed",destination=DEST)
    send(p,"upi/approve",409,**APPROVE)
    with transaction(api.state.engine) as db:
        assert db.get(upi.Submission,1).status=="PENDING"
        assert not db.scalar(select(Entry))
        assert ledger.balances(db)["cash"]==20000


def test_approval_rolls_back_and_cancels_reminder_on_retry(api,team,monkeypatch):
    from app.modules.operations import reminders
    from app.modules.identity.security import Denied

    p,c,uid,items=team
    send(p,"upi/configure",**PAYEE)
    oid=items[0]["id"]
    assert upload(c,[dict(id=oid,amount=20000)]).status_code==200
    with transaction(api.state.engine) as db:
        db.add(Delivery(recipient=uid,obligation=oid,event_key="test-due",channel="email",
                        scheduled=ledger.today(),due=upi.now(),state="queued"))

    def fail(db,receipt):
        raise Denied(409,"Simulated failure")

    with monkeypatch.context() as patch:
        patch.setattr(reminders,"confirmed",fail)
        send(p,"upi/approve",409,**APPROVE)
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(Journal)) and not db.scalar(select(Entry))
        assert db.get(upi.Submission,1).status=="PENDING"
        assert db.scalar(select(Delivery)).state=="queued"
        assert history(db,uid)[0]["pending"]==20000
    send(p,"upi/approve",**APPROVE)
    with transaction(api.state.engine) as db:
        assert db.scalar(select(Delivery.state).where(Delivery.obligation==oid))=="cancelled"
        assert history(db,uid)[0]["pending"]==0
