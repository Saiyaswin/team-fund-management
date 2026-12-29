"""One bank credit per receipt. Each reserved month has its own allocation key."""
from datetime import date
from sqlalchemy import select
from app.modules.contributions import service as fund
from app.modules.identity.models import User
from app.modules.identity.service import actual_slot
from . import ledger
from .models import Journal, Order, Split, CashSubmission
from .upi_models import Submission


HORIZON=12


def eligible(db,user,key):
    policy=db.scalar(select(fund.Policy))
    return (policy and key>=policy.start and user.state=="ACTIVE" and user.verified_at
            and user.decided_at and (policy.admins_pay or not actual_slot(db,user.id))
            and (policy.join_month or fund.month(user.decided_at)<key))


def parts(receipt):
    # Older receipts stored a single month.
    return receipt.details.get("months") or [dict(month=receipt.details["month"],amount=receipt.amount)]


def remaining_parts(db,members):
    """Trace unallocated paise to the originating receipt and month, including legacy rows."""
    stmt=select(Journal).where(True if members is None else Journal.member.in_(list(members)),
                               Journal.kind.in_(("advance","advance allocation"))).order_by(Journal.id)
    lots={}
    for row in db.scalars(stmt):
        if row.kind=="advance":
            for part in parts(row):
                lots[row.id,part["month"]]=[row,part["amount"]]
        else:
            source=row.details.get("source_month",row.details["month"])
            lot=lots[row.parent,source]
            lot[1]-=row.amount
            ledger.require(lot[1]>=0,"Advance reconciliation required.")
    for (_,source),(receipt,amount) in lots.items():
        if amount:
            yield receipt,date.fromisoformat(source),amount


def pending_months(db,uid):
    groups=db.scalars(select(Order.items).join(Submission,Submission.order_id==Order.id)
                      .where(Submission.member==uid,Submission.status=="PENDING"))
    claims=db.scalars(select(Order.items).join(CashSubmission).where(Order.member==uid,CashSubmission.status=="PENDING"))
    return {date.fromisoformat(i["month"]) for items in [*groups,*claims] for i in items if "month" in i}


def rate_for(rates,key):
    return next((r.amount for r in rates if r.effective_month<=key),0)


def forecast(db,user):
    policy=db.scalar(select(fund.Policy))
    if not policy:
        return [],[]
    key=max(policy.start,fund.following(ledger.today().replace(day=1)))
    rates=db.scalars(select(fund.Rate).order_by(fund.Rate.effective_month.desc())).all()
    issued=set(db.scalars(select(fund.Cycle.month)))
    pending=pending_months(db,user.id)
    paid={}
    credits=[]
    for receipt,source,amount in remaining_parts(db,[user.id]):
        if source in issued:
            credits.append(dict(receipt=receipt.id,month=source,amount=amount))
        else:
            paid[source]=paid.get(source,0)+amount
    if not eligible(db,user,key):
        return [],credits
    carry=sum(c["amount"] for c in credits)
    result=[]
    for _ in range(HORIZON):
        if key not in issued:
            rate=rate_for(rates,key)
            earmarked=paid.get(key,0)
            applied=min(carry,max(0,rate-earmarked))
            remaining=max(0,rate-earmarked-applied)
            excess=max(0,earmarked-rate)
            carry=carry-applied+excess
            result.append(dict(month=key,amount=remaining,rate=rate,paid=earmarked,
                               credit=applied,excess=excess,pending=key in pending))
        key=fund.following(key)
    return result,credits


def options(db,user):
    return [r for r in forecast(db,user)[0] if r["amount"] and not r["pending"]]


def upcoming(db,user):
    return next(iter(options(db,user)),None)


def allocate_cycle(db,key,issued,posted_on=None,new_receipt=None):
    if not issued:
        return
    by_member={item.member:item for item in issued}
    prior=set(db.scalars(select(fund.Cycle.month).where(fund.Cycle.month<key)))
    lots=[lot for lot in remaining_parts(db,by_member)
          if (lot[1]==key or lot[1] in prior) and (new_receipt is None or lot[0].id==new_receipt)]
    # Cover the selected month first, then use earlier excess in receipt order.
    lots.sort(key=lambda lot:(lot[1]!=key,lot[1],lot[0].id))
    balances={}
    for receipt,source,available in lots:
        uid=receipt.member
        obligation=by_member[uid]
        if uid not in balances:
            balances[uid]=next(r["pending"] for r in fund.history(db,uid) if r["id"]==obligation.id)
        amount=min(available,balances[uid])
        if amount:
            ref=f"{receipt.id}:{source}:{key}"
            method=receipt.details.get("method","UPI")
            journal=ledger.post(db,db.get(User,receipt.actor),"advance allocation",
                                "apply-advance:"+ref,"ADVANCE:"+ref,posted_on or key,
                                {"advances":amount,"contributions":-amount},
                                dict(method=method,automatic=True,month=key.isoformat(),
                                     source_month=source.isoformat()),
                                member=uid,parent=receipt.id)
            db.add(Split(journal=journal.id,obligation_id=obligation.id,amount=amount,
                         paid_at=journal.posted_at,method=method+" advance"))
            balances[uid]-=amount
            db.flush()
        if source==key and available>amount:
            ledger.notify(db,uid,f"credit:{receipt.id}:{key}",
                          f"TF-{receipt.id} · {fund.money(available-amount)} retained as advance credit "
                          f"after {key:%B %Y}. It will cover future eligible contributions.")
    from app.modules.operations.reminders import cancel_cleared
    for uid,balance in balances.items():
        if not balance:
            cancel_cleared(db,uid)


def approve(db,admin,order,row,credit):
    return post_advance(db,admin,order,"bank",row.utr,row.paid_on,
                        dict(method="UPI",receiver_id=row.receiver_id),credit)


def post_advance(db,admin,order,asset,ref,day,details,credit=None):
    member=db.get(User,order.member)
    allocated=[]
    ledger.require(len({part["month"] for part in order.items})==len(order.items))
    for part in order.items:
        key=date.fromisoformat(part["month"])
        obligation=db.scalar(select(fund.Obligation).join(fund.Cycle)
                             .where(fund.Cycle.month==key,fund.Obligation.member==member.id))
        if obligation:
            allocated.append((key,obligation))
        else:
            ledger.require(eligible(db,member,key) and not db.scalar(select(fund.Cycle.id).where(fund.Cycle.month==key)),
                           "Member eligibility has changed. Review before posting.")
    receipt=ledger.post(db,admin,"advance",f"order:{order.id}",asset.upper()+":"+ref,day,
                        {asset:order.amount,"advances":-order.amount},
                        dict(details,asset=asset,months=order.items),
                        order_id=order.id,member=member.id)
    if credit:
        ledger.match(db,credit,receipt)
    for key,obligation in sorted(allocated):
        allocate_cycle(db,key,[obligation],ledger.today(),receipt.id)
    from app.modules.operations.reminders import confirmed
    confirmed(db,receipt)
    return receipt


def notify_rate(db,rate,previous):
    if previous==rate.amount:
        return
    end=db.scalar(select(fund.Rate.effective_month).where(fund.Rate.effective_month>rate.effective_month)
                  .order_by(fund.Rate.effective_month).limit(1))
    period=f"from {rate.effective_month:%B %Y}"
    if end:
        period+=f" until {end:%B %Y} (exclusive)"
    for user in db.scalars(select(User).where(User.state=="ACTIVE",User.verified_at.is_not(None))):
        if eligible(db,user,rate.effective_month):
            ledger.notify(db,user.id,f"contribution-rate:{rate.id}",
                          f"Monthly contribution {period}: {fund.money(previous)} → {fund.money(rate.amount)}. "
                          "Check TeamPay for remaining amounts and advance credits.")
