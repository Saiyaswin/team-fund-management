"""A separate SQLite unit of work. Never write simulated loans to the member database."""
from contextlib import contextmanager, nullcontext
from threading import RLock
from sqlalchemy import create_engine, event, select, URL
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool

from app.db.engine import transaction
from app.db.metadata import metadata
from app.modules.identity.models import User, AdminSlot
from app.modules.identity.security import Denied, now
from . import ledger, loans, upi
from .models import Journal
from .upi_models import Receiver


@compiles(BIGINT,"sqlite")
@compiles(TINYINT,"sqlite")
def integer_sqlite(type_,compiler,**kw):
    return "INTEGER"


class LocalCipher:
    @staticmethod
    def encrypt(data):
        from tools.local_backup import protect
        return protect(data)

    @staticmethod
    def decrypt(data):
        from tools.local_backup import protect
        return protect(data,decrypt=True)


def attach(app,path=None):
    if app.state.production:
        raise RuntimeError("Local sandbox only")
    engine=create_engine(URL.create("sqlite",database=str(path) if path else None),
                         connect_args={"check_same_thread":False},poolclass=StaticPool,
                         hide_parameters=True)
    @event.listens_for(engine,"connect")
    def setup(conn,_):
        conn.create_collation("ascii_bin",lambda a,b:(a>b)-(a<b))
        conn.execute("PRAGMA foreign_keys=ON")
    if path:
        engine.archive_cipher=LocalCipher()
    metadata.create_all(engine, tables=[t for t in metadata.sorted_tables
        if t.name not in {"member_queries","query_messages","query_reads"}])
    app.state.loan_lock=RLock()
    app.state.loan_engine=engine


@contextmanager
def workspace(request,source,user):
    engine=getattr(request.app.state,"loan_engine",None)
    if engine is None:
        yield source
        return
    if request.app.state.production or engine is source.get_bind() or engine.dialect.name!="sqlite":
        raise Denied()
    with request.app.state.loan_lock,transaction(engine) as db:
        roles={s.user_id:s for s in source.scalars(select(AdminSlot))}
        roles.pop(source.info.get("restricted_actor"),None)
        db.info.update(loan_lab=True,roles=roles,monthly_bps=loans.monthly_rate(source))
        ids=set(source.scalars(select(User.id).where(User.state=="ACTIVE",User.verified_at.is_not(None),
                                                     User.decided_at.is_not(None))))
        if user.id not in ids:
            raise Denied()
        known={u.id:u for u in db.scalars(select(User))}
        at=now()
        for uid in ids-known.keys():
            db.add(User(id=uid,first="Sandbox",last=f"Member {uid}",email=f"{uid}@example.invalid",
                        mobile=str(uid),password_hash="disabled",created_at=at,decided_at=at,
                        verified_at=at,state="ACTIVE"))
        for uid,profile in known.items():
            profile.state="ACTIVE" if uid in ids else "SUSPENDED"
        db.flush()
        current=upi.latest(source)
        db.info["receiver_id"]=current.id if current else None
        cached=db.get(Receiver,current.id) if current else None
        if cached and cached.details!=current.details:
            raise Denied(409,"Test payment receiver does not match.")
        if current and not cached:
            db.add(Receiver(id=current.id,details=current.details,configured_by=current.configured_by,created_at=current.created_at))
            db.flush()
        if not db.scalar(select(Journal.id).where(Journal.event_key=="sandbox-opening")):
            ledger.post(db,user,"sandbox opening","sandbox-opening","SIM:OPENING",ledger.today(),
                        {"bank":1000000,"contributions":-1000000},{"synthetic":True})
        yield db


@contextmanager
def session(request):
    from app.modules.identity.web import db_for,actor
    # Serialize authentication and eligibility reads with the sandbox decision.
    with getattr(request.app.state,"loan_lock",nullcontext()),db_for(request) as source:
        if not hasattr(request.app.state,"loan_engine"):
            ledger.lock(source)
        user=actor(request,source)
        with workspace(request,source,user) as db:
            yield db,user
