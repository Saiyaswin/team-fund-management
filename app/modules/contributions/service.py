"""Month-of-obligation accounting. All amounts are integer paise."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.modules.identity.inputs import Input
from app.modules.identity.models import AdminSlot, User
from app.modules.identity.security import Denied, now
from app.modules.identity.service import ACTIVE, slot_for, permissions
from app.modules.audit.models import AuditEvent
from secrets import token_hex
from .models import Cycle, Obligation, Policy, Rate, Settlement
from app.modules.finance.feed import Allocation

IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")
DEFAULT = 20000
MANAGE = "contributions.manage"


def month(at):
    return at.astimezone(IST).date().replace(day=1)


def following(day):
    return (day + timedelta(days=32)).replace(day=1)


def money(value):
    return ("-" if value < 0 else "") + f"₹{abs(value) // 100:,}.{abs(value) % 100:02}"


class Effective(Input):
    effective: str = Field(pattern=r"^[2-9][0-9]{3}-(0[1-9]|1[0-2])$")


class Approval(Effective):
    admins: Literal["include", "exclude"]
    joining: Literal["current", "next"]
    confirm: Literal["approve"]


class Change(Effective):
    rupees: int = Field(gt=0, le=(2**63-1)//100)


class Selection(Input):
    ids: list[int] = Field(min_length=1)


def audit_setting(db,actor,action,record,changes):
    db.flush()
    db.add(AuditEvent(actor=actor.id,action=action,entity=record.__tablename__,entity_id=record.id,
                      request_key=token_hex(16),changes=changes,occurred_at=now()))


def configure(db, actor, data):
    slot = slot_for(db, actor.id)
    if not slot or not slot.is_primary:
        raise Denied()
    at = now()
    start = date.fromisoformat(data.effective + "-01")
    policy = db.scalar(select(Policy))
    rate=None
    if start <= month(at):
        raise Denied(422, "Choose a future month.")
    if isinstance(data, Approval):
        if not slot.is_primary:
            raise Denied()
        if policy:
            raise Denied(409, "The policy has already been approved.")
        db.add(Policy(start=start, admins_pay=data.admins == "include",
                      join_month=data.joining == "current", approved_by=actor.id, created_at=at))
        amount = DEFAULT
    else:
        if not policy or start < policy.start:
            raise Denied(409, "Choose a month on or after the approved start.")
        amount = data.rupees * 100
        if db.scalar(select(Cycle.id).where(Cycle.month>=start)):
            raise Denied(409,"An issued contribution cannot be repriced.")
        rate=db.scalar(select(Rate).where(Rate.effective_month==start))
        if rate and not slot.is_primary:
            raise Denied()
        previous=rate.amount if rate else db.scalar(select(Rate.amount).where(Rate.effective_month<start)
                           .order_by(Rate.effective_month.desc()).limit(1))
        if rate and previous==amount:
            raise Denied(409,"That rate is already scheduled.")
    if rate is None:
        rate=Rate(effective_month=start, amount=amount, set_by=actor.id, created_at=at)
        db.add(rate)
    elif db.get_bind().dialect.name=="mysql":
        try:
            changed=db.execute(text("UPDATE future_contribution_rates SET amount=:amount,set_by=:actor "
                                    "WHERE id=:key AND amount=:old"),
                               dict(amount=amount,actor=actor.id,key=rate.id,old=previous))
        except DBAPIError as exc:
            if exc.orig.args[0] in (1142,1143,1146):
                raise Denied(503,"Future rate editing requires scoped database access.") from None
            raise
        if changed.rowcount!=1:
            raise Denied(409,"Reload the rate schedule.")
        db.refresh(rate)
    else:
        rate.amount,rate.set_by=amount,actor.id
    changes=dict(data.model_dump(exclude={"confirm"}),amount_paise=amount)
    if isinstance(data,Change):
        changes["previous_paise"]=previous
    audit_setting(db,actor,"contributions.policy" if isinstance(data, Approval) else "contributions.rate",
                  rate,changes)
    if isinstance(data,Change):
        from app.modules.finance.advances import notify_rate
        notify_rate(db,rate,previous)


def cycle_eligible(db,uid,key):
    if db.get_bind().dialect.name=="mysql":
        return db.execute(text("CALL cycle_eligible(:uid,:month)"),dict(uid=uid,month=key)).scalar_one()==1
    from app.modules.operations.models import HistoricalPeriod
    rows=db.scalars(select(HistoricalPeriod).where(HistoricalPeriod.member==uid)).all()
    canceled={p.cancels for p in rows if p.cancels}
    periods=[p for p in rows if not p.cancels and p.source not in canceled]
    return not periods or any(p.starts and p.starts<=key and (not p.ends or key<=p.ends) for p in periods)


def generate(db, at=None, joining=None):
    """Replay is a no-op. Never reconstruct historical roles from today's roster."""
    at = at or now()
    key = month(at)
    policy = db.scalar(select(Policy))
    if not policy or key < policy.start:
        return 0
    cycle = db.scalar(select(Cycle).where(Cycle.month == key))
    if joining is not None:
        if not policy.join_month or not cycle:
            return 0
        rate = db.get(Rate, cycle.rate_id)
        people = [joining]
    else:
        if cycle:
            return 0
        rate = db.scalar(select(Rate).where(Rate.effective_month <= key)
                         .order_by(Rate.effective_month.desc()).limit(1))
        cycle = Cycle(month=key, rate_id=rate.id, created_at=at)
        db.add(cycle)
        db.flush()
        people = db.scalars(select(User).where(User.state == ACTIVE, User.verified_at.is_not(None))
                            .order_by(User.id).with_for_update(read=True)).all()
    admins = set(db.scalars(select(AdminSlot.user_id))) if not policy.admins_pay else set()
    issued = []
    for user in people:
        if user.id in admins or not user.decided_at or user.decided_at > at:
            continue
        if not policy.join_month and month(user.decided_at) == key:
            continue
        if joining and db.scalar(select(Obligation.id).where(Obligation.cycle_id == cycle.id,
                                                              Obligation.member == user.id)):
            continue
        if not cycle_eligible(db,user.id,key):
            continue
        issued.append(Obligation(member=user.id, due=rate.amount, cycle_id=cycle.id))
    db.add_all(issued)
    db.flush()
    from app.modules.finance.advances import allocate_cycle
    allocate_cycle(db,key,issued)
    return len(issued)


def history(db, uid, year=None):
    stmt = (select(Obligation, Cycle.month, Allocation)
            .join_from(Obligation, Cycle, Cycle.id == Obligation.cycle_id)
            .outerjoin(Allocation, Allocation.obligation_id == Obligation.id)
            .order_by(Cycle.month, Obligation.id, Allocation.paid_at))
    if uid is not None:
        stmt = stmt.where(Obligation.member == uid)
    if year:
        stmt = stmt.where(Cycle.month.between(date(year, 1, 1), date(year, 12, 31)))
    rows = {}
    for item, key, part in db.execute(stmt):
        row = rows.setdefault(item.id, dict(id=item.id, member=item.member, month=key,
                                             due=item.due, paid=0, events=[]))
        if part:
            row["paid"] += part.amount
            row["events"].append(dict(date=part.paid_at.astimezone(IST).date(),
                                      method=part.method, amount=part.amount))
        row["pending"] = item.due - row["paid"]
        if row["pending"] < 0:
            raise Denied(409, "Allocation reconciliation required.")
        row["status"] = "Paid" if not row["pending"] else "Partially paid" if row["paid"] else "Pending"
    return list(rows.values())


def totals(rows):
    return {k:sum(r[k] for r in rows) for k in ("due", "paid", "pending")}


def report(db, year, uid):
    rows = history(db, uid, year)
    grid = {}
    for r in rows:
        grid.setdefault(r["member"], {})[r["month"].month] = r
    months = [totals([r for r in rows if r["month"].month == i]) for i in range(1, 13)]
    from app.modules.finance.advances import remaining_parts
    credits={}
    for receipt,key,amount in remaining_parts(db,None if uid is None else [uid]):
        if key.year==year:
            grid.setdefault(receipt.member,{})
            cell=(receipt.member,key.month)
            credits[cell]=credits.get(cell,0)+amount
    return dict(credits=credits,grid=grid, annual=totals(rows), monthly=months,
                individual={k:totals(v.values()) for k,v in grid.items()})


def overview(db, year):
    # Aggregate in SQL. No member identifiers or payment evidence in team summaries.
    paid = (select(Allocation.obligation_id.label("oid"), func.sum(Allocation.amount).label("paid"))
            .group_by(Allocation.obligation_id).subquery())
    stmt = (select(Cycle.month, func.sum(Obligation.due), func.sum(func.coalesce(paid.c.paid, 0)))
            .join_from(Cycle, Obligation).outerjoin(paid, paid.c.oid == Obligation.id)
            .where(Cycle.month.between(date(year,1,1),date(year,12,31))).group_by(Cycle.month))
    months = [totals([]) for _ in range(12)]
    for key, due, amount in db.execute(stmt):
        months[key.month-1] = dict(due=int(due), paid=int(amount), pending=int(due-amount))
    return months


def preview(db, uid, data):
    chosen = [r for r in history(db, uid) if r["id"] in data.ids and r["pending"]]
    if len(chosen) != len(data.ids):
        raise Denied(409, "Choose distinct outstanding months from your own account.")
    total = totals(chosen)["pending"]
    return dict(currency="INR", amount=total, enabled=False,
                allocations=[dict(obligation=r["id"], amount=r["pending"]) for r in chosen],
                message=f"{len(chosen)} month(s) · {money(total)} outstanding. Preview only. Open TeamPay for payment options.")
