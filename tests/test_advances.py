from datetime import datetime, UTC
import pytest
from sqlalchemy import select

from app.db.engine import transaction
from app.modules.contributions import service as fund
from app.modules.finance import ledger, upi
from app.modules.finance.models import Journal, Line, Split, Entry
from app.modules.operations import reminders
from test_identity import api
from test_workspace import pair, write
from test_finance import send
from test_upi import upload, PAYEE, APPROVE


@pytest.fixture
def december(api,monkeypatch):
    admin,member,uid=pair(api)
    year=max(2026,ledger.today().year)
    at=datetime(year,12,31,18,29,59,tzinfo=UTC)
    for module in (fund,ledger,upi,reminders):
        monkeypatch.setattr(module,"now",lambda:at)
    key=fund.following(fund.month(at))
    assert write(admin,"contributions/approve",effective=key.strftime("%Y-%m"),admins="include",
                 joining="next",confirm="approve").status_code==200
    send(admin,"upi/configure",**PAYEE)
    with transaction(api.state.engine) as db:
        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(upi.latest(db)))
    return admin,member,uid,key,APPROVE.copy()


@pytest.mark.parametrize("late",[False,True])
def test_advance_posting(api,december,monkeypatch,late):
    from app.modules.members.activity import qualifying_dates
    admin,member,uid,key,approval=december
    page=member.get("/teampay").text
    assert 'id="advance-proof"' in page and 'id="upi-qr"' not in page
    assert "January" in page and "₹200.00" in page
    def claim(**changes):
        return upload(member,[],**dict(dict(advance=str(key),day=ledger.today().isoformat()),**changes)).status_code
    assert claim(amount=20001)==409
    assert claim(advance=str(key.replace(year=key.year+1)))==409
    assert claim()==200
    assert claim()==409 and claim(utr="123456789012")==409
    assert f'data-month="{key}"' not in member.get("/teampay").text
    send(member,"upi/approve",403,**approval)
    send(admin,"upi/approve",409,**dict(approval,utr="999999999999"))
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(Journal.id)) and not fund.history(db,uid)
        assert not list(qualifying_dates(db,[uid],ledger.today()))
    if not late:
        send(admin,"upi/approve",**approval)
        assert claim(utr="123456789012")==409
        with transaction(api.state.engine) as db:
            values=ledger.balances(db)
            assert values["bank"]==20000 and values["advances"]==-20000
            assert values["available"]==values["contributions"]==0
            assert not fund.history(db,uid)
    at=datetime(key.year,1,1,4,tzinfo=UTC)
    for module in (ledger,upi,reminders,fund):
        monkeypatch.setattr(module,"now",lambda:at)
    with transaction(api.state.engine) as db:
        assert fund.generate(db)==2
        assert fund.generate(db)==0
        db.add(reminders.Plan(actor=1,days=[1],clock="09:00",active=True,created_at=at))
        db.flush()
        reminders.enqueue(db,at)
    if late:
        page=member.get("/teampay").text
        assert "awaiting bank verification" in page and 'id="upi-qr"' not in page
        send(admin,"upi/approve",**approval)
    send(admin,"upi/approve",409,**approval)
    assert "Advance payment receipt" in member.get("/teampay").text
    statement=member.get(f"/payments?year={key.year}").text
    assert f"31-Dec-{key.year-1}" in member.get(f"/register-year?year={key.year}").text
    assert "Fully allocated" in admin.get(f"/payments?person_id={uid}&year={key.year}").text
    assert "Fully allocated" in statement and "Advance paid" in statement
    assert member.get("/history").text.count('class="pay-entry"')==1
    with transaction(api.state.engine) as db:
        values=ledger.balances(db)
        assert values["bank"]==values["available"]==20000
        assert values["advances"]==0 and values["contributions"]==-20000
        assert fund.history(db,uid)[0]["status"]=="Paid"
        assert db.scalars(select(Split)).one().amount==20000
        assert db.scalars(select(Entry)).one().matched
        assert len(db.scalars(select(Journal)).all())==2
        assert key in list(day for _,day in qualifying_dates(db,[uid],ledger.today()))
        assert sum(db.scalars(select(Line.delta)))==0
        assert not db.scalar(select(reminders.Delivery.id).where(reminders.Delivery.recipient==uid,
            reminders.Delivery.obligation.is_not(None),reminders.Delivery.state.in_(reminders.PENDING)))


def test_reject_partial_advance(api,december):
    admin,member,uid,key,approval=december
    proof=dict(advance=str(key),day=ledger.today().isoformat(),amount=7500)
    assert upload(member,[],**proof).status_code==200
    send(admin,"upi/reject",target=1,reason="Missing credit")
    with transaction(api.state.engine) as db:
        assert not db.scalar(select(Journal.id))
    assert upload(member,[],**proof,utr="123456789012").status_code==200
    send(admin,"upi/approve",**dict(approval,utr="123456789012",target=2))
    assert "₹125.00" in member.get("/teampay").text


def test_combined_advance_and_rate_protection(api,december,monkeypatch):
    admin,member,uid,key,approval=december
    feb=fund.following(key)
    mar=fund.following(feb)
    assert write(admin,"rates",effective=feb.strftime("%Y-%m"),rupees=250).status_code==200
    page=member.get("/teampay").text
    assert f'data-month="{feb}" value="25000"' in page
    first=dict(month=str(key),amount=20000)
    second=dict(month=str(mar),amount=25000)
    def claim(months,ref=approval["utr"]):
        return upload(member,[],months=months,day=ledger.today().isoformat(),utr=ref,
                      amount=sum(i["amount"] for i in months)).status_code
    assert claim([first,first])==409
    assert claim([first,dict(second,amount=25001)])==409
    assert claim([first,second])==200
    assert claim([second],"222222222222")==409
    assert write(admin,"rates",effective=mar.strftime("%Y-%m"),rupees=300).status_code==200
    send(admin,"upi/approve",**approval)
    assert "₹50.00 remaining" in member.get("/teampay").text
    assert write(admin,"rates",effective=mar.strftime("%Y-%m"),rupees=300).status_code==409
    assert claim([second],"333333333333")==409
    assert "Advance payment receipt" in member.get("/teampay").text
    with transaction(api.state.engine) as db:
        for month,held in [(1,25000),(2,25000),(3,0)]:
            at=datetime(key.year,month,1,4,tzinfo=UTC)
            monkeypatch.setattr(ledger,"now",lambda:at)
            assert fund.generate(db,at)==2
            assert fund.generate(db,at)==0
            balance=ledger.balances(db)
            assert balance["bank"]==45000 and balance["advances"]==-held
        assert [r["pending"] for r in fund.history(db,uid)]==[0,25000,5000]
        assert len(db.scalars(select(Split)).all())==2
        assert len(db.scalars(select(Entry)).all())==1


@pytest.mark.parametrize("late",[False,True])
def test_lower_rate_preserves_credit(api,december,monkeypatch,late):
    admin,member,uid,key,approval=december
    feb=fund.following(key)
    assert upload(member,[],advance=str(feb),day=ledger.today().isoformat()).status_code==200
    if not late:
        send(admin,"upi/approve",**approval)
    assert write(admin,"rates",effective=feb.strftime("%Y-%m"),rupees=75).status_code==200
    assert "Monthly contribution" in member.get("/notifications").text
    if not late:
        assert "₹125.00 will carry forward" in member.get("/teampay").text
    for month,held in [(1,20000),(2,12500),(3,5000),(4,0)]:
        at=datetime(key.year,month,1,4,tzinfo=UTC)
        for module in (ledger,upi,fund,reminders):
            monkeypatch.setattr(module,"now",lambda:at)
        with transaction(api.state.engine) as db:
            assert fund.generate(db,at)==2
            assert fund.generate(db,at)==0
        if month==2 and late:
            send(admin,"upi/approve",**approval)
        if month==2:
            assert "Advance credit ₹125.00" in member.get("/teampay").text
            assert "Advance credit ₹125.00" not in admin.get("/teampay").text
        with transaction(api.state.engine) as db:
            if month>1 or not late:
                values=ledger.balances(db)
                assert values["bank"]==20000 and values["advances"]==-held
                assert values["available"]==20000-held
    with transaction(api.state.engine) as db:
        assert [r["pending"] for r in fund.history(db,uid)]==[20000,0,0,2500]
        assert [r["pending"] for r in fund.history(db,1)]==[20000,7500,7500,7500]
        receipt=db.scalars(select(Journal).where(Journal.kind=="advance")).one()
        assert receipt.amount==20000
        assert sum(db.scalars(select(Journal.amount).where(Journal.parent==receipt.id)))==20000
