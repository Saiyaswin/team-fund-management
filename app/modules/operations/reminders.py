"""One local worker. A committed sending marker prevents ambiguous email replay."""
from datetime import datetime, timedelta, time
from typing import Literal
from pydantic import Field
from sqlalchemy import select, update
from app.db.engine import transaction
from app.modules.identity.inputs import Input
from app.modules.identity.models import User
from app.modules.identity.security import now, Denied
from app.modules.identity.mail import deliver
from app.modules.contributions.service import IST, history, money, audit_setting
from app.modules.finance.ledger import lock, notify
from .models import Plan, Delivery, Attempt

DAYS=[1,5,10,15,20,25,30]
PENDING=("queued","retry")


class Schedule(Input):
    days: str=Field(max_length=120,pattern=r"^ *[0-9]{1,2} *(, *[0-9]{1,2} *)*$")
    clock: str=Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    mode: Literal["enable","pause"]


def latest(db):
    return db.scalar(select(Plan).order_by(Plan.id.desc()).limit(1))


def configure(db,user,data):
    try:
        days=sorted({int(x) for x in data.days.split(",")})
        if days[0]<1 or days[-1]>31:
            raise ValueError
    except ValueError:
        raise Denied(422,"Choose comma-separated days from 1 to 31.") from None
    plan=Plan(actor=user.id,days=days,clock=data.clock,active=data.mode=="enable",created_at=now())
    db.add(plan)
    audit_setting(db,user,"reminders."+data.mode,plan,dict(days=days,clock=plan.clock,active=plan.active))
    db.execute(update(Delivery).where(Delivery.obligation.is_not(None),Delivery.state.in_(PENDING))
               .values(state="cancelled"))


def scheduled(plan,at):
    local=at.astimezone(IST)
    return bool(plan and plan.active and local.day in plan.days
                and local.time()>=time.fromisoformat(plan.clock))


def confirmed(db,receipt):
    db.add(Delivery(recipient=receipt.member,channel="email",event_key=receipt.event_key,
                    scheduled=receipt.business_date,due=now(),state="queued"))
    cancel_cleared(db,receipt.member)


def cancel_cleared(db,member):
    cleared=[r["id"] for r in history(db,member) if not r["pending"]]
    if cleared:
        db.execute(update(Delivery).where(Delivery.recipient==member,
                   Delivery.obligation.in_(cleared),Delivery.state.in_(PENDING)).values(state="cancelled"))


def enqueue(db,at):
    day=at.astimezone(IST).date()
    for abandoned in db.scalars(select(Delivery).where(Delivery.state=="sending",Delivery.due<=at)):
        finish(db,abandoned,"review",at)
    db.execute(update(Delivery).where(Delivery.state.in_(PENDING),Delivery.obligation.is_not(None),
               Delivery.scheduled<day).values(state="cancelled"))
    if not scheduled(latest(db),at):
        return
    existing=set(db.scalars(select(Delivery.event_key).where(Delivery.scheduled==day)))
    active=set(db.scalars(select(User.id).where(User.state=="ACTIVE",User.verified_at.is_not(None))))
    for r in history(db,None):
        key=f"due:{r['id']}:{day}"
        if r["member"] in active and r["pending"] and r["month"]<=day and key not in existing:
            for channel in ("in-app","email"):
                db.add(Delivery(recipient=r["member"],obligation=r["id"],scheduled=day,
                                due=at,channel=channel,state="queued",event_key=key))


def prepare(db,at):
    row=db.scalar(select(Delivery).where(Delivery.state.in_(PENDING),Delivery.due<=at)
                  .order_by(Delivery.id).limit(1).with_for_update())
    if row is None:
        return None
    user=db.get(User,row.recipient)
    message="A payment was verified in your TeamFund sandbox. See TeamPay for your receipt."
    valid=user.state=="ACTIVE" and user.verified_at
    if row.obligation:
        current=next((x for x in history(db,user.id) if x["id"]==row.obligation),None)
        valid=valid and current and current["pending"] and scheduled(latest(db),at) and row.scheduled==at.astimezone(IST).date()
        if valid:
            message=f"{current['month']:%b %Y} · {money(current['pending'])} outstanding. Check My Payments."
    if not valid:
        row.state="cancelled"
        return False
    row.attempts+=1
    if row.channel=="in-app":
        notify(db,user.id,row.event_key,message)
        finish(db,row,"sent",at)
        return False
    row.state="sending"
    row.due=at+timedelta(minutes=5)
    return row.id,user.email,message


def finish(db,row,state,at):
    row.state=state
    if state=="sent":
        row.sent_at=at
    elif state=="retry":
        if row.attempts>=4:
            row.state="failed"
        else:
            row.due=at+timedelta(minutes=2**row.attempts)
    db.add(Attempt(delivery=row.id,number=row.attempts,tried_at=at,result=row.state))


def tick(engine,sender=deliver,clock=now):
    with transaction(engine) as db:
        lock(db,shared=True)
        enqueue(db,clock())
    for _ in range(200):
        with transaction(engine) as db:
            lock(db,shared=True)
            task=prepare(db,clock())
        if task is None:
            break
        if not task:
            continue
        uid,email,message=task
        try:
            sender(email,"notification",message,clock()+timedelta(days=7))
            result="sent"
        except ConnectionRefusedError:
            result="retry"
        except Exception:
            result="review"
        with transaction(engine) as db:
            row=db.get(Delivery,uid,with_for_update=True)
            if row.state=="sending":
                finish(db,row,result,clock())
