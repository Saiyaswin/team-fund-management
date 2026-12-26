"""Rollback-only reminder rehearsal. No outbound transport is invoked."""
from datetime import datetime, timedelta, UTC
import os
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.contributions import service as fund
from app.modules.finance import inputs, ledger, teampay
from app.modules.identity.models import User
from app.modules.operations import reminders as r
from test_mysql_live import connection


@pytest.mark.skipif(os.getenv("TEAMFUND_JANUARY_TEST")!="1", reason="isolated MySQL test")
def test_january_reminders(connection,monkeypatch):
    assert tuple(connection.exec_driver_sql("SELECT DATABASE(),CURRENT_USER()").one())==(
        "teamfund_test","teamfund_test_user@127.0.0.1")
    tables=(User,fund.Policy,fund.Rate,fund.Cycle,fund.Obligation,r.Plan,r.Delivery,
            teampay.Journal,teampay.Order,teampay.Split)
    for table in tables:
        assert connection.scalar(select(table.id).limit(1)) is None
    before=datetime(2026,12,25,tzinfo=UTC)
    at=datetime(2027,1,1,3,30,tzinfo=UTC)
    for mod in (r,ledger,teampay,fund):
        monkeypatch.setattr(mod,"now",lambda:at)
    def session():
        return Session(connection,join_transaction_mode="create_savepoint")

    with session() as db:
        users=[]
        for _ in range(3):
            key=uuid4().hex
            users.append(User(first="Synthetic",last="Test",email=key+"@example.invalid",
                              mobile=key,password_hash="disabled",state="ACTIVE",
                              created_at=before,decided_at=before,verified_at=before))
        db.add_all(users)
        db.flush()
        unpaid,partial,paid=users
        db.add(fund.Policy(start=at.date(),admins_pay=True,join_month=False,
                           approved_by=unpaid.id,created_at=before))
        db.add(fund.Rate(effective_month=at.date(),amount=20000,set_by=unpaid.id,created_at=before))
        plan=r.Plan(days=[1,5,10,15,20,25,30],actor=unpaid.id,active=True,clock="09:00",created_at=before)
        db.add(plan)
        db.flush()
        assert fund.generate(db,at)==3
        for day in range(1,32):
            when=at.replace(day=day)
            assert not r.scheduled(plan,when-timedelta(seconds=1))
            assert r.scheduled(plan,when)==(day in plan.days)
        assert not r.scheduled(plan,at.replace(month=2,day=28))
        r.enqueue(db,at-timedelta(seconds=1))
        db.flush()
        assert not db.scalar(select(r.Delivery.id))
        r.enqueue(db,at)
        db.flush()
        for user,amount in [(partial,7500),(paid,20000)]:
            oid=fund.history(db,user.id)[0]["id"]
            ref=uuid4().hex.upper()
            order=teampay.create(db,unpaid,inputs.Order(method="CASH",member=user.id,
                ref=ref,amount=amount,items=[dict(id=oid,amount=amount)]),True)
            teampay.verify(db,unpaid,inputs.Verify(link=order.id,ref=ref,amount=amount,
                day=at.date(),destination=teampay.DESTINATION,checked="confirmed"))
        db.flush()
        expected={unpaid.email:"₹200.00",partial.email:"₹125.00"}
        cancelled=db.scalars(select(r.Delivery).where(r.Delivery.recipient==paid.id,
                             r.Delivery.obligation.is_not(None))).all()
        assert len(cancelled)==2 and all(d.state=="cancelled" for d in cancelled)
        for day in (1,5):
            when=at.replace(day=day)
            r.enqueue(db,when)
            db.flush()
            seen=[]
            while True:
                task=r.prepare(db,when)
                if task is None:
                    break
                if task:
                    uid,email,message=task
                    row=db.get(r.Delivery,uid)
                    if row.obligation:
                        assert expected[email] in message and "Jan 2027" in message
                        seen.append(email)
                    r.finish(db,row,"sent",when)
                db.flush()
            assert sorted(seen)==sorted(expected)
        db.commit()  # Release savepoint only. The fixture owns the outer transaction.

    assert connection.in_transaction()
    with session() as restarted:
        r.enqueue(restarted,when)
        restarted.flush()
        assert r.prepare(restarted,when) is None
        assert len(restarted.scalars(select(r.Delivery).where(r.Delivery.obligation.is_not(None))).all())==10
    connection.rollback()
    for table in tables:
        assert connection.scalar(select(table.id).limit(1)) is None
