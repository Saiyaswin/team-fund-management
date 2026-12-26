"""Operator-only MySQL last-seat race using isolated temporary test identities."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from sqlalchemy import text, select
from app.db.engine import transaction, build_engine
from app.modules.identity.models import AdminSlot, User
from app.modules.identity.security import Denied, now
from app.modules.identity.service import administer
from tools.local_profile import load_profile


def check(operator):
    web=build_engine(load_profile("test","web"))
    addresses=[uuid4().hex+"@example.test" for _ in range(9)]
    with operator.connect() as connection:
        if connection.exec_driver_sql("SELECT DATABASE()").scalar_one()!="teamfund_test":
            raise RuntimeError("Test only")
        if connection.exec_driver_sql("SELECT COUNT(*) FROM admin_slots").scalar_one():
            raise RuntimeError("Test administrator already exists")
    with transaction(operator) as db:
        at=now()
        users=[User(first="Race",last="Fixture",email=email,mobile=uuid4().hex,
                    state="ACTIVE",verified_at=at,decided_at=at,created_at=at,
                    password_hash="disabled") for email in addresses]
        db.add_all(users)
        db.flush()
        ids=[user.id for user in users]
        db.add(AdminSlot(slot=1,user_id=ids[0],appointed_at=at))
    try:
        barrier=Barrier(2)
        def act(uid,action="appoint",race=False,second=False):
            with transaction(web) as db:
                if race:
                    barrier.wait(timeout=10)
                from app.modules.finance.ledger import lock
                lock(db)
                actor=db.scalar(select(User).where(User.id==ids[1 if second else 0]).with_for_update())
                administer(db,actor,uid,action,confirmed=action=="appoint_primary")
        act(ids[1],"appoint_primary")
        for uid in ids[2:7]:
            act(uid)
        def compete(uid):
            try:
                act(uid,race=True,second=uid==ids[8])
                return True
            except Denied as exc:
                assert exc.status==409
                return False
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(compete,ids[7:]))
        assert sum(results)==1
        with operator.connect() as conn:
            rows=conn.exec_driver_sql("SELECT slot,user_id FROM admin_slots ORDER BY slot").all()
            assert [s for s,_ in rows]==list(range(1,9))
            assert rows[-2][1]==ids[7+results.index(True)]
        act(rows[-2][1],"grant_suspend")
        act(rows[-2][1],"revoke")
        act(ids[7+results.index(False)])
    finally:
        web.dispose()
        with operator.begin() as conn:
            for email in reversed(addresses):
                uid = conn.scalar(text("SELECT id FROM users WHERE email=:e AND first='Race' "
                                       "AND last='Fixture' FOR UPDATE"), {"e":email})
                if uid is None:
                    continue
                for statement in (
                    "DELETE FROM admin_grants WHERE secondary_slot IN "
                    "(SELECT id FROM admin_slots WHERE user_id=:id)",
                    "DELETE FROM admin_slots WHERE user_id=:id",
                    "DELETE FROM audit_events WHERE entity='users' AND entity_id=:id",
                    "DELETE FROM sessions WHERE user_id=:id",
                    "DELETE FROM tokens WHERE user_id=:id",
                    "DELETE FROM profiles WHERE user_id=:id",
                    "UPDATE users SET decided_by=NULL WHERE id=:id",
                    "DELETE FROM users WHERE id=:id",
                ):
                    conn.execute(text(statement), {"id":uid})
