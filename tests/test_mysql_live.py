"""Opt-in synthetic tests. Never use a migration account for these checks."""
from datetime import UTC, datetime
import os
from uuid import uuid4

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError
from app.db.engine import build_engine
from app.modules.identity.models import User
from tools.local_profile import load_profile

pytestmark = pytest.mark.skipif(os.getenv("TEAMFUND_LIVE_TEST") != "1",
                               reason="requires disposable MySQL teamfund_test")


@pytest.fixture
def connection():
    settings = load_profile("test", "web")
    engine = build_engine(settings)
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                yield conn
            finally:
                if tx.is_active:
                    tx.rollback()
    finally:
        engine.dispose()


def test_live_mysql_session(connection):
    row = connection.exec_driver_sql("SELECT CURRENT_USER(),DATABASE(),@@session.time_zone").one()
    assert tuple(row) == ("teamfund_test_user@127.0.0.1", "teamfund_test", "+00:00")
    assert connection.exec_driver_sql("SHOW SESSION STATUS LIKE 'Ssl_version'").one()[1] in ("TLSv1.2","TLSv1.3")
    assert connection.exec_driver_sql("SHOW SESSION STATUS LIKE 'Ssl_cipher'").one()[1]


@pytest.mark.parametrize("sql", ["USE teamfund_dev", "SELECT version_num FROM alembic_version LIMIT 0",
                                 "SELECT id FROM audit_events LIMIT 0"])
def test_live_denials(connection, sql):
    with pytest.raises(DBAPIError) as exc:
        connection.exec_driver_sql(sql)
    assert exc.value.orig.args[0] in (1044, 1142, 1143)


def test_live_constraints_and_rollback(connection):
    now = datetime.now(UTC)
    token = uuid4().hex
    user = dict(first="Synthetic", last="Fixture", email=token + "@example.invalid",
                mobile=token, password_hash="disabled", state="PENDING", created_at=now)
    user_id = connection.execute(insert(User).values(**user)).lastrowid
    assert connection.scalar(select(User.created_at).where(User.id == user_id)) == now
    with pytest.raises(DBAPIError) as exc:
        connection.execute(insert(User).values(**user))
    assert exc.value.orig.args[0] == 1062
    for slot, owner, expected in [(8, user_id, 3819), (2, 9223372036854775807, 1452)]:
        with pytest.raises(DBAPIError) as exc:
            # The runtime can only insert through the additional-administrator view in revision 0007.
            connection.execute(text("INSERT INTO secondary_slots "
                                    "(slot,user_id,appointed_by,appointed_at) "
                                    "VALUES (:slot,:owner,:actor,UTC_TIMESTAMP(6))"),
                               {"slot": slot, "owner": owner, "actor": user_id})
        assert exc.value.orig.args[0] in ((3819, 1369) if slot == 8 else (expected,))
    connection.rollback()
    assert connection.scalar(select(User.id).where(User.id == user_id)) is None


def test_no_direct_primary_insert(connection):
    with pytest.raises(DBAPIError) as exc:
        connection.exec_driver_sql("INSERT INTO admin_slots(slot,user_id,appointed_at) "
                                   "SELECT 1, id, UTC_TIMESTAMP(6) FROM users WHERE 1=0")
    assert exc.value.orig.args[0] in (1142, 1143)


def test_mysql_signup_verification(connection):
    from sqlalchemy.orm import Session
    from app.modules.identity import service
    from app.modules.identity.inputs import Registration, Verification

    unique = uuid4().hex
    entry = Registration(first="Synthetic", last="Tester", email=unique+"@example.test",
                         mobile="+91"+str(uuid4().int)[:10], password=unique,
                         confirm_password=unique, age=30, address="Fixture")
    with Session(connection, join_transaction_mode="create_savepoint") as db:
        _, _, code, _ = service.register(db, entry)
        assert service.verify_email(db, Verification(email=entry.email,token=code))
        db.flush()
        assert db.scalar(select(User.state).where(User.email == entry.email)) == service.PENDING
        db.rollback()
    assert connection.scalar(select(User.id).where(User.email == entry.email)) is None


def test_workspace_rollback(connection):
    from sqlalchemy.orm import Session
    from test_workspace import seed
    from app.modules.members import service as people
    from app.modules.contributions import service as fund

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        u=seed(db)
        uid=u.id
        people.edit(db,u,people.Edit(first="Synthetic",last="Test",age=28))
        people.share(db,u,people.Sharing(field="contact",audience="all"))
        assert people.directory(db,uid,"Synthetic",uid=uid)[0]["name"]=="Synthetic Test"
        assert fund.report(db,2032,uid)["annual"]["pending"]==45000
        assert fund.overview(db,2032)[0]["due"]>=20000
        assert people.details(db,uid,uid)["shared"]["status"]==["Jan 2032 · Pending","Feb 2032 · Pending"]
        db.rollback()
    assert connection.scalar(select(User.id).where(User.id==uid)) is None
    assert connection.scalar(select(fund.Policy.id)) is None


@pytest.mark.parametrize("sql",["UPDATE obligations SET due=0 WHERE 1=0",
                                "INSERT INTO verified_allocations SELECT * FROM verified_allocations WHERE 1=0",
                                "DELETE FROM rates WHERE 1=0"])
def test_immutable_contributions(connection,sql):
    with pytest.raises(DBAPIError) as exc:
        connection.exec_driver_sql(sql)
    assert exc.value.orig.args[0] in (1142,1143)


def test_sandbox_journal_rollback(connection):
    from sqlalchemy.orm import Session
    from test_workspace import seed
    from app.modules.finance import inputs,ledger,teampay
    from app.modules.finance.models import Journal,Line
    from app.modules.contributions import service as fund

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        user=seed(db)
        key=uuid4().hex.upper()
        rows=fund.history(db,user.id)
        items=[dict(id=r["id"],amount=1000) for r in rows]
        order=teampay.create(db,user,inputs.Order(ref=key,amount=2000,method="CASH",items=items),True)
        journal=teampay.verify(db,user,inputs.Verify(link=order.id,ref=key,amount=2000,
            checked="confirmed",destination=teampay.DESTINATION,day=ledger.today()))
        jid=journal.id
        assert sum(db.scalars(select(Line.delta).where(Line.journal==jid)))==0
        assert fund.totals(fund.history(db,user.id))["paid"]==2000
        teampay.refund(db,user,inputs.Refund(target=jid,ref="R"+key,amount=1000,day=ledger.today(),
                                            items=items[:1],note="Sandbox"))
        assert fund.totals(fund.history(db,user.id))["paid"]==1000
        db.rollback()
    assert connection.scalar(select(Journal.id).where(Journal.id==jid)) is None


@pytest.mark.parametrize("sql",["UPDATE journals SET amount=0 WHERE 1=0",
                                "DELETE FROM journal_lines WHERE 1=0",
                                "UPDATE payment_splits SET amount=1 WHERE 1=0"])
def test_posted_rows_are_immutable(connection,sql):
    with pytest.raises(DBAPIError) as exc:
        connection.exec_driver_sql(sql)
    assert exc.value.orig.args[0] in (1142,1143)


def test_operations_mysql_rollback(connection):
    from sqlalchemy.orm import Session
    from test_workspace import seed
    from test_operations import ROWS
    from app.modules.operations import documents,archive,reminders
    from app.modules.operations.models import Batch,Delivery
    from datetime import timedelta
    with Session(connection,join_transaction_mode="create_savepoint") as db:
        u=seed(db)
        batch=archive.stage(db,u,documents.excel(ROWS))
        bid=batch.id
        archive.confirm(db,u,bid,batch.digest)
        assert len(archive.read(db,batch))==5
        reminders.configure(db,u,reminders.Schedule(days="5",clock="09:00",mode="enable"))
        at=datetime(2032,2,5,5,tzinfo=UTC)
        reminders.enqueue(db,at)
        db.flush()
        assert db.scalar(select(Delivery.id).where(Delivery.recipient==u.id))
        reminders.prepare(db,at)
        db.flush()
        db.rollback()
    assert connection.scalar(select(Batch.id).where(Batch.id==bid)) is None


def test_archive_delete_denied(connection):
    with pytest.raises(DBAPIError) as exc:
        connection.exec_driver_sql("DELETE FROM import_rows WHERE 1=0")
    assert exc.value.orig.args[0] in (1142,1143)


def test_upi_private_evidence_rollback(connection):
    from sqlalchemy.orm import Session
    from test_workspace import seed
    from app.modules.finance import upi
    from app.modules.contributions.service import history

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        user=seed(db)
        receiver=upi.Receiver(configured_by=user.id,created_at=upi.now(),
                              details=upi.seal(db,b'{"name":"Fixture","vpa":"demo@example"}'))
        db.add(receiver)
        db.flush()
        item=history(db,user.id)[0]
        utr=f"{uuid4().int%10**12:012d}"
        claim=upi.Claim(receiver=receiver.id,amount=1000,day=upi.today(),utr=utr,
                        items=[dict(id=item["id"],amount=1000)],width=1,height=1)
        upi.submit(db,user,claim,b"rgba")
        db.flush()
        row=db.scalar(select(upi.Submission).where(upi.Submission.utr==utr))
        assert row.status=="PENDING" and upi.seal(db,row.screenshot,True).startswith(b"\x89PNG")
        assert upi.receiver_view(db)["live"] is False
        assert db.scalar(select(upi.Journal.id).where(upi.Journal.order_id==row.order_id)) is None
        db.rollback()
    assert connection.scalar(select(upi.Submission.id).where(upi.Submission.utr==utr)) is None


def test_scoped_rate_views(connection):
    from datetime import date
    from sqlalchemy.orm import Session
    from test_workspace import seed
    from app.modules.finance import loans, inputs
    from app.modules.contributions import service as fund

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        actor=seed(db)
        assert loans.monthly_rate(db)==500
        loans.configure_rate(db,actor,inputs.LoanRate(percent="6.25"))
        assert loans.monthly_rate(db)==625
        loans.configure_rate(db,actor,inputs.LoanRate(percent="4"))
        assert loans.monthly_rate(db)==400
        with pytest.raises(DBAPIError) as denied:
            db.execute(text("INSERT INTO loan_rate_settings (name,value,updated_by,updated_at) "
                            "VALUES ('other.setting',JSON_OBJECT(),:actor,UTC_TIMESTAMP())"),dict(actor=actor.id))
        assert denied.value.orig.args[0]==1369
        db.add(fund.Rate(effective_month=date(2032,3,1),amount=20000,set_by=actor.id,created_at=fund.now()))
        db.flush()
        change=text("UPDATE future_contribution_rates SET amount=21000,set_by=:actor WHERE effective_month=:m")
        for month,expected in [(1,0),(2,0),(3,1)]:
            assert db.execute(change,dict(m=date(2032,month,1),actor=actor.id)).rowcount==expected
        assert db.scalar(select(fund.Rate.amount).where(fund.Rate.effective_month==date(2032,3,1)))==21000
        db.rollback()
    assert connection.scalar(text("SELECT COUNT(*) FROM loan_rate_settings"))==0
    assert connection.scalar(select(fund.Policy.id)) is None
