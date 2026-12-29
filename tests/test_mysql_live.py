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
                         confirm_password=unique, age=30, address="Fixture",gender="Female")
    with Session(connection, join_transaction_mode="create_savepoint") as db:
        _, _, code, _ = service.register(db, entry)
        assert service.verify_email(db, Verification(email=entry.email,token=code))
        from app.modules.identity.auth_models import Profile
        from app.modules.members.service import Rule,FIELDS
        profile=db.scalar(select(Profile).join(User).where(User.email==entry.email))
        assert profile.gender=="Female"
        assert len(db.scalars(select(Rule).where(Rule.owner==profile.user_id,Rule.audience=="private")).all())==len(FIELDS)
        profile.gender="Other"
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


def test_history_session_denials(connection):
    for table in ("historical_records","historical_logins","member_overview"):
        with pytest.raises(DBAPIError) as error:
            connection.exec_driver_sql("SELECT * FROM "+table+" LIMIT 0")
        assert error.value.orig.args[0] in (1142,1143)
    params=(1,uuid4().hex)
    assert not connection.exec_driver_sql("CALL history_read(%s,%s,1)",params).all()
    assert not connection.exec_driver_sql("CALL history_people(%s,%s)",params).all()
    assert connection.exec_driver_sql("CALL history_append(%s,%s,'DENIED',NULL,NULL,'x')",params).rowcount==0



def test_query_grants_and_rollback(connection):
    from sqlalchemy.orm import Session
    from app.modules.members.query_models import Conversation, Message, Seen
    with Session(connection,join_transaction_mode="create_savepoint") as db:
        at=datetime.now(UTC)
        u=User(first="Support",last="Test",email=uuid4().hex+"@example.test",mobile=uuid4().hex,
               state="ACTIVE",password_hash="disabled",created_at=at,verified_at=at)
        db.add(u)
        db.flush()
        t=Conversation(member=u.id,subject="Test",category="Account",status="Open",updated_at=at)
        db.add(t)
        db.flush()
        m=Message(sender=u.id,thread=t.id,body="Private test",created_at=at)
        db.add(m)
        db.flush()
        t.status="Resolved"
        db.add(Seen(thread=t.id,reader=u.id,latest=m.id))
        db.flush()
        assert db.scalar(select(Message.body).where(Message.id==m.id))=="Private test"
        with pytest.raises(DBAPIError):
            connection.exec_driver_sql("UPDATE query_messages SET body='changed' WHERE id=%s",(m.id,))
        with pytest.raises(DBAPIError):
            connection.exec_driver_sql("DELETE FROM member_queries WHERE id=%s",(t.id,))
        db.rollback()


def test_mysql_history_roundtrip(connection):
    from datetime import timedelta
    from sqlalchemy.orm import Session
    from app.modules.identity.auth_models import LoginSession
    from app.modules.identity import service
    from app.modules.operations import history as h
    from app.modules.operations.models import Batch
    from app.modules.identity.security import Denied
    from test_history import entries

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        at=datetime.now(UTC)
        uid=uuid4().hex
        u=User(first="History",last="Fixture",email=uid+"@example.test",mobile=uid,state="ACTIVE",
               password_hash="disabled",created_at=at,verified_at=at,decided_at=at)
        db.add(u)
        db.flush()
        approver=User(first="Approver",last="Fixture",email=uuid4().hex+"@example.test",mobile=uuid4().hex,
                      state="ACTIVE",password_hash="disabled",created_at=at,verified_at=at,decided_at=at)
        db.add(approver)
        db.flush()
        u.decided_by=approver.id
        session=LoginSession(user_id=u.id,jwt_id=uuid4().hex*2,refresh_digest=uuid4().hex*2,
                             expires_at=at+timedelta(minutes=10))
        db.add(session)
        db.flush()
        db.info["history_session"]=(u.id,session.jwt_id)
        with pytest.raises(Denied):
            h.candidates(db,u)
        assert db.execute(text("CALL overview_name(:id,:sid,'Blocked')"),dict(id=u.id,sid=session.jwt_id)).rowcount==0
        assert db.execute(text("CALL history_append(:id,:sid,'DENIED',NULL,NULL,'x')"),
                          dict(id=u.id,sid=session.jwt_id)).rowcount==0
        db.execute(text("INSERT INTO second_primary (slot,user_id,appointed_by,appointed_at) "
                        "VALUES (8,:id,:actor,UTC_TIMESTAMP(6))"),dict(id=u.id,actor=approver.id))
        assert u.id not in h.candidates(db,u)
        service.audit(db,"login",u,u.id)
        db.flush()
        assert u.id in h.candidates(db,u)
        from app.modules.members import overview
        overview.rename(db,u,"Fixture Team")
        assert overview.read(db,u)==("Fixture Team",{})
        rows=entries(u.id)[:5]
        rows[0].update(last="2025-10",end="2025-11-03")
        bid=h.stage(db,u,rows)
        h.confirm(db,u,bid,db.get(Batch,bid).digest)
        assert len(h.records(db,u,True))==5
        from app.modules.members import payments
        from app.modules.operations import reports
        statement=h.records(db,u,statement=True)
        tx=payments.transactions(db,u,[],statement)
        assert len(tx)==4 and sum(t["amount"] for t in tx if t["parts"])==30000
        annual=reports.annual_grid(db,u,2025,False,False)
        assert annual["annual"]==dict(due=40000,paid=30000,pending=10000)
        assert annual["grid"][u.id][10]["status"]=="Partially paid"
        assert annual["missing"][u.id,12]=="Not a member"
        assert h.fund.cycle_eligible(db,u.id,h.day("2025-10-01"))
        assert not h.fund.cycle_eligible(db,u.id,h.day("2027-01-01"))
        assert h.summary(db,u,h.records(db,u))["historical"]==30000
        assert overview.read(db,u)[1]["2025-09"]["paid"]==20000
        assert overview.joining_dates(db,u.id)[u.id]==h.day("2025-09-02")
        assert db.execute(text("CALL overview_champions(:id,:sid)"),dict(id=u.id,sid=session.jwt_id)).all()==[]
        from app.modules.identity.security import Security
        service.renew(db,Security(),u,session)
        db.flush()
        with pytest.raises(Denied):
            overview.read(db,u)
        assert not overview.joining_dates(db,u.id)
        session.revoked_at=at
        db.flush()
        assert not h.records(db,u)
        db.rollback()


def test_history_concurrent_journal_retry(connection):
    """A second writer cannot reserve the same key until the first rolls back."""
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy.orm import Session
    from app.modules.finance import ledger
    from app.modules.finance.models import Journal

    key="history:"+uuid4().hex
    def post(db):
        token=uuid4().hex
        u=User(first="Synthetic",last="Race",email=token+"@example.invalid",mobile=token,
               password_hash="disabled",state="PENDING",created_at=datetime.now(UTC))
        db.add(u)
        db.flush()
        return ledger.post(db,u,"history donation",key,key.upper(),ledger.today(),
                           {"cash":100,"donations":-100},{})

    with Session(connection,join_transaction_mode="create_savepoint") as db:
        post(db)
        def contender():
            with connection.engine.connect() as other,Session(other) as second:
                other.exec_driver_sql("SET SESSION innodb_lock_wait_timeout=1")
                try:
                    post(second)
                except DBAPIError as error:
                    assert error.orig.args[0]==1205
                    second.rollback()
                else:
                    pytest.fail("A competing journal reserved the same source")
        with ThreadPoolExecutor(max_workers=1) as workers:
            workers.submit(contender).result(timeout=15)
        db.rollback()
    connection.rollback()
    with Session(connection) as retry:
        assert post(retry).id
        retry.rollback()
    assert connection.scalar(select(Journal.id).where(Journal.event_key==key)) is None
