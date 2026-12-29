from typing import Literal
from pydantic import Field, field_validator
from sqlalchemy import and_, case, delete, func, or_, select

from app.modules.identity.inputs import Input, Registration, Gender
from app.modules.identity.models import User
from app.modules.identity.auth_models import Profile
from app.modules.identity.service import ACTIVE, audit
from app.modules.identity.security import Denied
from app.modules.contributions.models import Cycle, Obligation
from app.modules.finance.feed import Allocation as Settlement
from app.modules.contributions.service import IST, money
from .models import Rule, Recipient

FIELDS = dict(joined="Original team joining date", contact="Contact information (name, email and phone)", status="Monthly payment status and contribution activity",
              dates="Payment dates", total="Total contributions", pending="Pending contributions",
              methods="Payment methods", loans="Loan details", repayments="Loan repayments",
              history="Transaction history")
ACTIVE_ONLY = and_(User.state == ACTIVE, User.verified_at.is_not(None), User.decided_at.is_not(None))


def require_member(db, uid):
    if db.scalar(select(User.id).where(User.id == uid, ACTIVE_ONLY)) is None:
        raise Denied()


class Edit(Input):
    gender: Gender | None = None
    blank_gender = field_validator("gender",mode="before")(lambda v: None if v=="" else v)
    first: str = Field(min_length=1, max_length=191)
    last: str = Field(min_length=1, max_length=191)
    age: int | None = Field(default=None, ge=1, le=130)
    address: str | None = Field(default=None, max_length=500)
    clean_name = field_validator("first","last")(lambda v: Registration.name(v))
    blank = field_validator("age","address", mode="before")(lambda v: Registration.optional(v))


class Sharing(Input):
    field: str
    audience: Literal["private","selected","all"]
    viewers: list[int] = Field(default_factory=list)


def edit(db, actor, data):
    actor.first, actor.last = data.first, data.last
    profile = db.scalar(select(Profile).where(Profile.user_id == actor.id))
    if profile is None:
        profile = Profile(user_id=actor.id)
        db.add(profile)
    if "gender" in data.model_fields_set:
        profile.gender=data.gender
    profile.age, profile.address = data.age, data.address
    audit(db, "profile.edit", actor, actor.id)


def share(db, actor, data):
    require_member(db, actor.id)
    ids = set(data.viewers) if data.audience == "selected" else set()
    if data.field not in FIELDS or (data.audience == "selected" and not ids):
        raise Denied(422, "Choose a field and at least one recipient for selected sharing.")
    if ids and (actor.id in ids or any(i < 1 or i >= 2**64 for i in ids) or
                set(db.scalars(select(User.id).where(ACTIVE_ONLY, User.id.in_(ids)))) != ids):
        raise Denied(422, "Select other active members only.")
    rule = db.scalar(select(Rule).where(Rule.owner == actor.id, Rule.field == data.field))
    if rule is None:
        rule = Rule(owner=actor.id, field=data.field)
        db.add(rule)
    else:
        db.execute(delete(Recipient).where(Recipient.rule_id == rule.id))
    rule.audience = data.audience
    db.flush()
    db.add_all(Recipient(rule_id=rule.id, viewer=i) for i in ids)
    audit(db, "privacy." + data.field + "." + data.audience, actor, actor.id)


def preferences(db, uid):
    require_member(db, uid)
    rules = {field: dict(audience="private" if field=="joined" else "all", viewers=[]) for field in FIELDS}
    for r in db.scalars(select(Rule).where(Rule.owner == uid, Rule.field.in_(FIELDS))):
        rules[r.field] = dict(audience=r.audience, viewers=list(db.scalars(
            select(Recipient.viewer).where(Recipient.rule_id == r.id))))
    return rules


def hidden(viewer):
    # Only saved overrides can hide an allowlisted field. No preference is written on read.
    selected = select(Recipient.id).where(Recipient.rule_id == Rule.id, Recipient.viewer == viewer).exists()
    return and_(Rule.field.in_(FIELDS), Rule.audience != "all",
                or_(Rule.audience != "selected", ~selected))


def directory(db, viewer, q="", scope="all", uid=None):
    require_member(db, viewer)
    excluded = select(Rule.field).where(Rule.owner == User.id, hidden(viewer))
    visible = or_(User.id == viewer, ~excluded.where(Rule.field == "contact").exists())
    name = case((visible, User.first + " " + User.last))
    stmt = select(User.id, name.label("name"), case((visible, User.email)).label("email"),
                  case((visible, User.mobile)).label("mobile")).where(ACTIVE_ONLY)
    if uid is not None:
        stmt = stmt.where(User.id == uid)
    if uid is None:
        share_status = or_(User.id == viewer, ~excluded.where(Rule.field == "status").exists())
        stmt = stmt.add_columns(case((share_status, User.decided_at)).label("approved"))
    if q.strip():
        term = q.strip()[:191]
        stmt = stmt.where(or_(name.icontains(term, autoescape=True),
                              User.id == (int(term) if term.isascii() and term.isdigit() and len(term)<20 else -1)))
    rows=[dict(row) for row in db.execute(stmt.order_by(User.id)).mappings()]
    if uid is not None:
        return rows
    from .activity import classify
    from .overview import joining_dates
    dates=joining_dates(db,viewer)
    for row in rows:
        row["joined"]=dates.get(row["id"])
    return classify(db,rows,scope)


def details(db, viewer, uid):
    people = directory(db, viewer, uid=uid)
    if not people:
        raise Denied(404, "Member unavailable.")
    person = people[0]
    fields = set(FIELDS)
    if uid != viewer:
        fields.difference_update(db.scalars(select(Rule.field).where(Rule.owner == uid, hidden(viewer))))
    info = {}
    if "joined" in fields:
        from .overview import joining_dates
        joined=joining_dates(db,viewer).get(uid)
        if joined:
            info["joined"]=[joined.strftime("%d %B %Y")]
    if fields & {"total", "pending", "status"}:
        paid = func.coalesce(func.sum(Settlement.amount), 0)
        lines = (select(Cycle.month.label("period"), Obligation.due, paid.label("paid"))
                 .join_from(Obligation, Cycle).outerjoin(Settlement).where(Obligation.member == uid)
                 .group_by(Cycle.month, Obligation.due).subquery())
        if "status" in fields:
            state = case((lines.c.paid == lines.c.due, "Paid"),
                         (lines.c.paid > 0, "Partially paid"), else_="Pending")
            info["status"] = [f"{key:%b %Y} · {label}" for key,label in
                              db.execute(select(lines.c.period, state).order_by(lines.c.period))]
        for key, col in (("total", lines.c.paid), ("pending", lines.c.due-lines.c.paid)):
            if key in fields:
                info[key] = [money(int(db.scalar(select(func.sum(col))) or 0))]
    for key, col in (("dates", Settlement.paid_at), ("methods", Settlement.method),
                     ("history", Settlement.amount)):
        if key in fields:
            values = db.scalars(select(col).join_from(Settlement, Obligation)
                                .where(Obligation.member == uid).order_by(Settlement.id))
            info[key] = [str(v.astimezone(IST).date()) if key == "dates" else
                         money(v) if key == "history" else v for v in values]
    for key in fields & {"loans","repayments"}:
        info[key] = ["Lending unavailable"]
    return dict(**person, shared=info)
