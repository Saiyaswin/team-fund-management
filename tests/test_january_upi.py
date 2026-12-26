"""Explicit opt-in only. Use an empty teamfund_test and roll back every write."""
from datetime import date, datetime, UTC
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit, parse_qs
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules.contributions import service as fund
from app.modules.finance import upi, ledger
from app.modules.finance.models import Line, Split
from app.modules.identity.models import User
from app.modules.identity.security import Denied
from app.modules.operations import reminders
from test_mysql_live import connection


@pytest.mark.skipif(os.getenv("TEAMFUND_JANUARY_TEST")!="1", reason="isolated MySQL and Node test")
def test_january_upi(connection,monkeypatch):
    assert tuple(connection.exec_driver_sql("SELECT DATABASE(),CURRENT_USER()").one()) == (
        "teamfund_test","teamfund_test_user@127.0.0.1")
    before=datetime(2026,12,25,tzinfo=UTC)
    at=datetime(2026,12,31,18,30,tzinfo=UTC)
    day=date(2027,1,1)
    for module in (fund,ledger,upi,reminders):
        monkeypatch.setattr(module,"now",lambda:at)
    assert ledger.today()==day
    tables=(User,fund.Policy,fund.Rate,fund.Cycle,fund.Obligation,upi.Receiver,
            upi.Submission,upi.Entry,upi.Order,upi.Journal,Line,Split)
    for table in tables:
        assert connection.scalar(select(table.id).limit(1)) is None, "Requires empty test schema"

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        def fixture(when):
            key=uuid4().hex
            return User(first="Synthetic",last="Fixture",email=key+"@example.invalid",
                        mobile=key,password_hash="disabled",state="ACTIVE",
                        created_at=when,verified_at=when,decided_at=when)

        admin,member,new=fixture(before),fixture(before),fixture(at)
        db.add_all([admin,member,new])
        db.flush()
        # Use the restricted slot-2 view. Never bootstrap a primary administrator.
        db.execute(text("INSERT INTO secondary_slots (slot,user_id,appointed_by,appointed_at) "
                        "VALUES (2,:uid,:uid,:at)"),dict(uid=admin.id,at=before))
        db.add(fund.Policy(start=day,admins_pay=True,join_month=False,approved_by=admin.id,created_at=before))
        db.add(fund.Rate(effective_month=day,amount=20000,set_by=admin.id,created_at=before))
        receiver=upi.Receiver(configured_by=admin.id,created_at=before,
            details=upi.seal(db,b'{"name":"A & B","vpa":"fund@example"}'))
        db.add(receiver)
        db.flush()
        assert fund.generate(db,before)==0
        assert fund.generate(db)==2
        assert fund.generate(db)==0
        assert not fund.history(db,new.id)
        assert fund.history(db,admin.id)[0]["pending"]==20000
        item,=fund.history(db,member.id)
        assert item["month"]==day and item["pending"]==20000

        monkeypatch.setattr(upi,"APPROVED_RECEIVER",upi.receiver_pin(receiver))
        uri=upi.receiver_view(db)["uri"]
        decoded=subprocess.check_output(["node",str(Path(__file__).with_name("decode_upi.cjs")),uri],
                                        cwd=Path(__file__).resolve().parents[1],text=True,timeout=15)
        parts=urlsplit(decoded.strip())
        assert (parts.scheme,parts.netloc)==("upi","pay")
        assert parse_qs(parts.query)==dict(pa=["fund@example"],pn=["A & B"],cu=["INR"],am=["200.00"])

        credit=dict(utr="012345678901",day=day,amount=20000)
        claim=upi.Claim(**credit,receiver=receiver.id,items=[dict(id=item["id"],amount=20000)],
                        width=2,height=2)
        pixels=b"rgba"*4
        upi.submit(db,member,claim,pixels)
        db.flush()
        row=db.scalars(select(upi.Submission)).one()
        assert row.status=="PENDING" and upi.seal(db,row.screenshot,True)==upi.png(2,2,pixels)
        assert not db.scalar(select(upi.Journal.id))
        another=claim.model_copy(update={"utr":"123456789012"})
        for repeat in (claim,another):
            with pytest.raises(Denied):
                upi.submit(db,member,repeat,pixels)
        approval=upi.Approval(utr=credit["utr"],target=row.id,checked="confirmed")
        with pytest.raises(Denied):
            upi.review(db,member,approval)
        upi.review(db,admin,approval)
        db.flush()
        assert row.status=="APPROVED" and row.reviewer==admin.id
        with pytest.raises(Denied):
            upi.review(db,admin,approval)
        with pytest.raises(Denied):
            upi.submit(db,member,another,pixels)
        receipt=db.scalars(select(upi.Journal)).one()
        assert receipt.kind=="collection" and receipt.amount==20000 and receipt.order_id==row.order_id
        assert upi.context(db,member)["submissions"][0][2]==receipt.id
        assert db.scalars(select(upi.Entry)).one().matched
        assert db.scalars(select(Split)).one().amount==20000
        assert sorted(db.scalars(select(Line.delta)))==[-20000,20000]
        assert ledger.balances(db)["bank"]==20000
        assert fund.history(db,member.id)[0]["pending"]==0
        assert fund.history(db,admin.id)[0]["pending"]==20000
        db.rollback()
    for table in tables:
        assert connection.scalar(select(table.id).limit(1)) is None
