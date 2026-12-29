"""All writes run within the caller's transaction. No authority is taken from JWT role claims."""
from datetime import timedelta
import secrets
import hmac
from datetime import UTC

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.orm import undefer

from app.modules.audit.models import AuditEvent
from .auth_models import LoginSession, Profile, Token
from .models import AdminGrant, AdminSlot, User
from .security import Denied, digest, now, password_hash, password_ok

VERIFY, PENDING, ACTIVE = "PENDING_EMAIL", "PENDING_APPROVAL", "ACTIVE"
SUSPEND = "members.suspend"
ADMIN_LIMIT = 8
LOGIN_ERROR = "Unable to sign in. Check your credentials and membership status."


def audit(db, action, user, actor=None):
    db.add(AuditEvent(actor=actor, action=action, entity="users", entity_id=user.id,
                      request_key=secrets.token_hex(16), changes={"state": user.state}, occurred_at=now()))


def revoke(db, uid):
    db.execute(update(LoginSession).where(LoginSession.user_id == uid,
                                         LoginSession.revoked_at.is_(None)).values(revoked_at=now()))


# One process in development. Production provides the shared private signing material.
OTP_KEY = secrets.token_bytes(32)
OTP_TTL = timedelta(minutes=5)
COOLDOWN = timedelta(seconds=60)


def verification_digest(user, code, expires):
    binding = f"teamfund/email/verify/v1:{user.id}:{user.email}:{expires.astimezone(UTC).isoformat()}:{code}"
    return hmac.digest(OTP_KEY, binding.encode(), "sha256").hex()


def issue_code(db, user, purpose):
    at = now()
    if purpose == "verify":
        recent = db.scalars(select(Token).where(Token.user_id == user.id, Token.purpose == "email-otp-v1",
                            Token.expires_at > at - timedelta(minutes=5))
                            .order_by(Token.id.desc()).limit(4)).all()
        if recent and (recent[0].expires_at - OTP_TTL + COOLDOWN > at or len(recent) >= 4):
            raise Denied(429, "Please wait before requesting another verification code.")
        expires = at + OTP_TTL
        while True:
            code = f"{secrets.randbelow(1000000):06d}"
            if not any(hmac.compare_digest(row.digest, verification_digest(user, code, row.expires_at))
                       for row in recent):
                break
        stored = verification_digest(user, code, expires)
    elif purpose == "reset":
        code = secrets.token_urlsafe(32)
        expires = at + timedelta(minutes=15)
        stored = digest(code)
    else:
        raise Denied()

    db.execute(update(Token).where(Token.user_id == user.id, Token.purpose.in_(("verify","email-otp-v1") if purpose=="verify" else ("reset",)),
                                   Token.consumed_at.is_(None)).values(consumed_at=now()))
    db.add(Token(user_id=user.id, purpose="email-otp-v1" if purpose=="verify" else purpose, digest=stored, expires_at=expires))
    return user.email, purpose, code, expires


def register(db, data):
    encoded = password_hash(data.password.get_secret_value())
    if db.scalar(select(User.id).where(or_(User.email == data.email, User.mobile == data.mobile))):
        return None
    user = User(first=data.first, last=data.last, email=data.email, mobile=data.mobile,
                password_hash=encoded, state=VERIFY, created_at=now())
    db.add(user)
    db.flush()
    if data.age is not None or data.address or data.gender:
        db.add(Profile(user_id=user.id, age=data.age, address=data.address, gender=data.gender))
    if data.gender in ("Female","Other","Prefer not to say"):
        from app.modules.members.service import FIELDS, Rule
        db.add_all(Rule(owner=user.id,field=field,audience="private") for field in FIELDS)
    audit(db, "registered", user)
    return issue_code(db, user, "verify")


def request_code(db, email, purpose):
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user and ((purpose == "verify" and user.state == VERIFY)
                 or (purpose == "reset" and user.verified_at and user.state in (PENDING, ACTIVE))):
        return issue_code(db, user, purpose)


def cancel_verification(db, message):
    email, _, code, expires = message
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user:
        db.execute(update(Token).where(Token.user_id == user.id,Token.purpose == "email-otp-v1",
                   Token.digest == verification_digest(user, code, expires),Token.consumed_at.is_(None))
                   .values(consumed_at=now()))


def verify_email(db, data):
    """Return false on mismatch so failed attempts commit before HTTP rejection."""
    user = db.scalar(select(User).where(User.email == data.email).with_for_update())
    if not user or user.state != VERIFY or user.verified_at:
        return False
    token = db.scalar(select(Token).where(Token.user_id == user.id,Token.purpose == "email-otp-v1")
                      .order_by(Token.id.desc()).limit(1).with_for_update())
    at = now()
    if not token or token.consumed_at or token.expires_at <= at or token.expires_at > at + OTP_TTL:
        return False
    # Consumed attempt markers contain no submitted code. Serialize on the account.
    marker = f"otp-fail:{token.id}"
    failures = list(db.scalars(select(Token.purpose).where(Token.user_id == user.id,
                         Token.purpose.like("otp-fail:%"),Token.expires_at > at).limit(15)))
    if len(failures) >= 15:
        raise Denied(429, "Too many attempts. Please wait before trying again.")
    expected = verification_digest(user, data.token.get_secret_value(), token.expires_at)
    if not hmac.compare_digest(token.digest,expected):
        db.add(Token(user_id=user.id,purpose=marker,digest=secrets.token_hex(32),
                     consumed_at=at,expires_at=at+timedelta(minutes=15)))
        if failures.count(marker) >= 4:
            token.consumed_at = at
        return False
    token.consumed_at = at
    user.verified_at, user.state = at, PENDING
    audit(db,"verify",user)
    return True


def consume(db, data, purpose):
    if purpose != "reset":
        raise Denied(400,"Use the verification form.")
    query = select(Token).where(Token.digest == digest(data.token.get_secret_value()),
                                Token.purpose == purpose)
    uid = db.scalar(query.with_only_columns(Token.user_id))
    invalid = Denied(400, "That code is invalid or expired. Request a fresh code.")
    if not uid:
        raise invalid
    user = db.scalar(select(User).where(User.id == uid).with_for_update())
    token = db.scalar(query.with_for_update())
    if not token or token.consumed_at or token.expires_at <= now():
        raise invalid
    if user.state not in (PENDING, ACTIVE) or not user.verified_at:
        raise invalid
    user.password_hash = password_hash(data.password.get_secret_value())
    revoke(db, uid)
    token.consumed_at = now()
    audit(db, purpose, user)


SESSION_DAYS = 30


def new_session(db,security,uid,workspace=None):
    row=LoginSession(user_id=uid, expires_at=now()+timedelta(days=SESSION_DAYS))
    db.add(row)
    return sign_pair(security,row,workspace)


def renew(db,security,user,row):
    # The principal and session are already locked by authenticate. Retire the
    # old session atomically without giving the web account expiry UPDATE rights.
    row.revoked_at=now()
    return new_session(db,security,user.id,db.info.get('workspace'))


def sign_pair(security, row, workspace=None):
    row.jwt_id = secrets.token_hex(32)
    refresh = security.sign(row.user_id, row.jwt_id, "refresh", row.expires_at, workspace)
    row.refresh_digest = digest(refresh)
    access = security.sign(row.user_id, row.jwt_id, "access", min(row.expires_at, now() + timedelta(minutes=10)), workspace)
    return access, refresh


def login(db, security, data):
    user = db.scalar(select(User).options(undefer(User.password_hash))
                     .where(User.email == data.email).with_for_update())
    good = password_ok(user.password_hash if user else security.dummy, data.password.get_secret_value())
    if not good or not user or not user.verified_at:
        raise Denied(401, LOGIN_ERROR)
    if user.state == PENDING:
        return None
    if user.state != ACTIVE:
        raise Denied(401, LOGIN_ERROR)
    seat=actual_slot(db,user.id)
    db.info["choose_workspace"]=bool(seat and seat.is_primary)
    audit(db, "login", user, user.id)
    return new_session(db,security,user.id)


def authenticate(db, security, raw, kind="access"):
    claims = security.decode(raw, kind)
    uid = int(claims["sub"])
    user = db.scalar(select(User).where(User.id == uid).with_for_update())
    row = db.scalar(select(LoginSession).where(LoginSession.user_id == uid,
                    LoginSession.jwt_id == claims["sid"]).with_for_update())
    if (not user or not user.verified_at or user.state != ACTIVE or not row or row.revoked_at
            or row.expires_at <= now() or (kind == "refresh" and
                not secrets.compare_digest(row.refresh_digest, digest(raw)))):
        raise Denied(401, "Please sign in again.")
    db.info['history_session']=(user.id,row.jwt_id)
    seat=actual_slot(db,user.id)
    primary=bool(seat and seat.is_primary)
    db.info["primary_session"]=primary
    db.info["workspace"]=claims.get("workspace") if primary else None
    db.info["restricted_actor"]=uid if primary and db.info["workspace"]!="admin" else None
    return user, row


def slot_for(db,uid):
    if db.info.get("restricted_actor")==uid:
        return None
    return actual_slot(db,uid)


def actual_slot(db, uid):
    return db.scalar(select(AdminSlot).where(AdminSlot.user_id == uid).with_for_update(read=True))


def permissions(db, slot):
    if not slot:
        return set()
    if slot.is_primary:
        return {SUSPEND, "contributions.manage"}
    return set(db.scalars(select(AdminGrant.permission).where(AdminGrant.secondary_slot == slot.id)))


def dashboard(db, actor):
    slot = slot_for(db, actor.id)
    if not slot:
        raise Denied()
    can_suspend = SUSPEND in permissions(db, slot)
    pending = db.execute(select(User.id, User.first, User.last, User.email)
                         .where(User.state == PENDING, User.verified_at.is_not(None))
                         .order_by(User.created_at)).all()
    members = []
    administrators=[]
    for seat,first,last in db.execute(select(AdminSlot,User.first,User.last)
                                     .join(User,User.id==AdminSlot.user_id).order_by(AdminSlot.slot)):
        rights=permissions(db,seat) if slot.is_primary else set()
        administrators.append(dict(id=seat.user_id,primary=seat.is_primary,number=seat.slot,name=f"{first} {last}",
                                   suspend=SUSPEND in rights,finance="contributions.manage" in rights))
    if can_suspend or slot.is_primary:
        members = db.execute(select(User.id, User.first, User.last, User.state)
                             .where(User.state.in_((ACTIVE, "SUSPENDED")),User.verified_at.is_not(None),
                                    User.decided_at.is_not(None),
                                    ~User.id.in_(select(AdminSlot.user_id)))
                             .order_by(User.id)).all()
    primary_count=sum(a["primary"] for a in administrators)
    return dict(primary_count=primary_count,additional_count=len(administrators)-primary_count,pending=pending, members=members, administrators=administrators,
                available=ADMIN_LIMIT-len(administrators),admin_limit=ADMIN_LIMIT,
                primary=slot.is_primary, can_suspend=can_suspend)


def administer(db, actor, uid, action, *, confirmed=False):
    slot = slot_for(db, actor.id)
    if not slot or uid == actor.id:
        raise Denied()
    if action in ("suspend", "restore"):
        if SUSPEND not in permissions(db, slot):
            raise Denied()
    elif action not in ("approve", "reject"):
        if not slot.is_primary or action not in ("appoint_primary", "appoint", "revoke", "grant_suspend", "remove_suspend", "grant_finance", "remove_finance"):
            raise Denied()
        if action=="appoint_primary" and (slot.slot!=1 or not confirmed):
            raise Denied()
    target = db.scalar(select(User).where(User.id == uid).with_for_update())
    if not target or not target.verified_at:
        raise Denied()
    existing = slot_for(db, uid)
    conflict = Denied(409, "This account changed. Reload the administrator page.")
    if action in ("approve", "reject"):
        if existing or target.state != PENDING or target.decided_at:
            raise conflict
        target.state = ACTIVE if action == "approve" else "REJECTED"
        target.decided_by, target.decided_at = actor.id, now()
    elif action in ("suspend", "restore"):
        if existing:
            raise Denied()
        if target.state != (ACTIVE if action == "suspend" else "SUSPENDED"):
            raise conflict
        target.state = "SUSPENDED" if action == "suspend" else ACTIVE
    elif action in ("appoint","appoint_primary"):
        if existing or target.state != ACTIVE or not target.decided_at:
            raise conflict
        # Both primaries serialize on the original primary user before authentication.
        used=set(db.scalars(select(AdminSlot.slot).order_by(AdminSlot.slot).with_for_update(read=True)))
        second=action=="appoint_primary"
        seats=(8,) if second else range(2,8)
        free=next((n for n in seats if n not in used),None)
        if free is None:
            raise Denied(409,"No available position for this role.")
        view="second_primary" if second else "secondary_slots"
        db.execute(text(f"INSERT INTO {view}(slot,user_id,appointed_by,appointed_at) "
                        "VALUES (:seat,:uid,:actor,:ts)"),
                   {"seat": free,"uid": uid, "actor": actor.id, "ts": now().replace(tzinfo=None).isoformat(" ")})
    else:
        if not existing or existing.is_primary:
            raise Denied()
        clear = delete(AdminGrant).where(AdminGrant.secondary_slot == existing.id)
        permission = "contributions.manage" if action.endswith("_finance") else SUSPEND
        if action == "revoke":
            db.execute(clear)
            db.execute(text("DELETE FROM secondary_slots WHERE id=:id"), {"id": existing.id})
        elif action.startswith("grant_"):
            if permission in permissions(db, existing):
                raise conflict
            db.add(AdminGrant(secondary_slot=existing.id, permission=permission,
                              granted_by=actor.id, granted_at=now()))
        else:
            db.execute(clear.where(AdminGrant.permission == permission))
    if action == "approve":
        from app.modules.contributions.service import generate
        db.flush()
        generate(db, target.decided_at, joining=target)
    revoke(db, target.id)
    db.execute(update(Token).where(Token.user_id == uid, Token.consumed_at.is_(None))
               .values(consumed_at=now()))
    audit(db, action, target, actor.id)


def bootstrap(db, email, password):
    """Only for the private operator command. Runtime cannot insert into admin_slots."""
    if db.scalar(select(AdminSlot.id).where(AdminSlot.slot == 1).with_for_update()):
        raise Denied(409, "Primary administrator already exists.")
    user = db.scalar(select(User).options(undefer(User.password_hash))
                     .where(User.email == email).with_for_update())
    if (not user or user.state != PENDING or not user.verified_at or user.decided_at
            or not password_ok(user.password_hash, password)):
        raise Denied()
    user.state, user.decided_at, user.decided_by = ACTIVE, now(), user.id
    db.add(AdminSlot(slot=1, user_id=user.id, appointed_at=now()))
    revoke(db, user.id)
    audit(db, "bootstrap", user, user.id)
    db.flush()
