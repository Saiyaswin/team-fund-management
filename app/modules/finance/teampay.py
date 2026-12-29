"""Sandbox payment boundary. No live adapter or client confirmation endpoint."""
from datetime import datetime, time
from urllib.parse import urlencode
from sqlalchemy import select, func
from app.modules.contributions.models import Obligation
from app.modules.contributions.service import IST, history
from app.modules.identity.models import User
from app.modules.identity.security import Denied, now
from .models import Order, Journal, Split, Entry
from .ledger import require, find, post, match, today

DESTINATION="TEAMFUND-SANDBOX-INR"


class SandboxUPI:
    @staticmethod
    def intent(order):
        # Reserved invalid destination. Even the outer scheme cannot launch a UPI app.
        return "sandbox:upi://pay?"+urlencode(dict(pa="teamfund@invalid.example",pn="TeamFund Sandbox",
                  am=f"{order.amount//100}.{order.amount%100:02}",cu="INR",tr=f"TEST-{order.id}"))

    @staticmethod
    def statement(db,c,order):
        entry=find(db,Entry,c.target)
        require(not entry.matched and entry.delta==order.amount and entry.ref==c.ref and
                entry.booked_on==c.day and c.destination==DESTINATION)
        return entry


def check_items(db,uid,items):
    ids=[i["id"] for i in items]
    require(len(set(ids))==len(ids))
    locked=db.scalars(select(Obligation.id).where(Obligation.member==uid,Obligation.id.in_(ids))
                      .order_by(Obligation.id).with_for_update(read=True)).all()
    require(len(locked)==len(ids))
    from .models import CashSubmission
    claims=db.scalars(select(Order.items).join(CashSubmission).where(Order.member==uid,CashSubmission.status=="PENDING"))
    reserved={i["month"] for group in claims for i in group}
    pending={r["id"]:r["pending"] for r in history(db,uid) if str(r["month"]) not in reserved}
    require(all(0<i["amount"]<=pending.get(i["id"],0) for i in items),"Check outstanding months.")


def create(db,user,c,admin):
    uid=c.member or user.id
    if uid==user.id and db.info.get("primary_session") and db.info.get("workspace")!="member":
        raise Denied()
    if (uid!=user.id or c.method=="CASH") and not admin:
        raise Denied()
    require(find(db,User,uid).state=="ACTIVE")
    items=[dict(id=i.id,amount=i.amount) for i in c.items]
    check_items(db,uid,items)
    require(sum(i["amount"] for i in items)==c.amount)
    order=Order(member=uid,entered_by=user.id,key=f"{user.id}:{c.ref}",method=c.method,
                amount=c.amount,items=items,created_at=now())
    db.add(order)
    db.flush()
    return order


def verify(db,user,c):
    order=db.scalar(select(Order).where(Order.id==c.link).with_for_update(read=True))
    require(order and order.method not in ("DIRECT_UPI","CASH_CLAIM") and order.amount==c.amount and c.day<=today() and
            c.destination==DESTINATION and c.checked=="confirmed")
    require(not db.scalar(select(Journal.id).where(Journal.order_id==order.id)))
    check_items(db,order.member,order.items)
    require(sum(i["amount"] for i in order.items)==order.amount)
    asset={"CASH":"cash","GATEWAY":"clearing"}.get(order.method,"bank")
    if asset=="cash":
        from .cash import duplicate
        months={r["id"]:str(r["month"]) for r in history(db,order.member)}
        duplicate(db,order.member,c.day,c.amount,[dict(month=months[i["id"]]) for i in order.items])
    statement=SandboxUPI.statement(db,c,order) if asset=="bank" else None
    if asset=="clearing":
        require(c.gateway=="simulated-capture" and c.ref==f"SIM-{order.id}")
    details=dict(asset=asset,method=order.method,entered_by=order.entered_by,
                 mode="sandbox manual",remarks=c.note,destination=DESTINATION)
    return post_collection(db,user,order,asset,c.ref,c.day,details,statement)


def post_collection(db,user,order,asset,ref,day,details,statement):
    journal=post(db,user,"collection",f"order:{order.id}",asset.upper()+":"+ref,day,
                 {asset:order.amount,"contributions":-order.amount},details,
                 member=order.member,order_id=order.id)
    if statement:
        match(db,statement,journal)
    for item in order.items:
        db.add(Split(journal=journal.id,obligation_id=item["id"],amount=item["amount"],
                     paid_at=datetime.combine(day,time.min,tzinfo=IST),method=details["method"]))
    db.flush()
    from app.modules.operations.reminders import confirmed
    confirmed(db,journal)
    return journal


def refund(db,user,c):
    receipt=find(db,Journal,c.target)
    require(receipt.kind=="collection" and c.day>=receipt.business_date)
    asset=receipt.details["asset"]
    if asset=="clearing":
        settled=db.scalar(select(Journal).where(Journal.parent==receipt.id,Journal.kind=="settle"))
        require(settled and settled.business_date<=c.day,"Settle gateway funds first.")
        asset="bank"
    require(len({i.id for i in c.items})==len(c.items) and sum(i.amount for i in c.items)==c.amount)
    for item in c.items:
        original=db.scalar(select(Split.amount).where(Split.journal==receipt.id,Split.obligation_id==item.id))
        refunded=db.scalar(select(func.sum(Split.amount)).join(Journal)
                           .where(Journal.parent==receipt.id,Split.obligation_id==item.id)) or 0
        require(original and item.amount<=original+refunded)
    entry=post(db,user,"refund","refund:"+c.ref,asset.upper()+":"+c.ref,c.day,
               {"contributions":c.amount,asset:-c.amount},{"reason":c.note},parent=receipt.id,member=receipt.member)
    for item in c.items:
        db.add(Split(journal=entry.id,obligation_id=item.id,amount=-item.amount,
                     paid_at=datetime.combine(c.day,time.min,tzinfo=IST),method="REFUND"))
    db.flush()
