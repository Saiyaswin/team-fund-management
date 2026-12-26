"""Monthly due dates always refer to the original IST funding date."""
from calendar import monthrange
from datetime import date,timedelta
from sqlalchemy import select
from .models import Journal,Request,Notice
from .ledger import require,notify,today
from app.modules.contributions.service import money


def anniversary(origin, months):
    year,index=divmod(origin.year*12+origin.month-1+months,12)
    month=index+1
    return date(year,month,min(origin.day,monthrange(year,month)[1]))


def calculate(start,maturity,principal,bps,day,payments):
    """Replay verified payments in date/receipt order, rounding cumulative period earnings."""
    require(day>=start and (not payments or day>=payments[-1].business_date),
            "Payment date precedes a verified transaction.")
    index=paid=0
    buckets={}
    left=start
    month=1
    while True:
        right=anniversary(start,month)
        divisor=(right-left).days*10000
        cursor=left
        weighted=rounded=0
        # A maturity stub is due immediately but never shifts the monthly anchor.
        dates=[maturity,right] if left<maturity<right else [right]
        for due in dates:
            stop=min(day,due)
            while index<len(payments) and payments[index].business_date<=stop:
                row=payments[index]
                weighted+=principal*(row.business_date-cursor).days
                # Only the principal retired early earns the missing days. Paid
                # portions never participate in later daily balance segments.
                weighted+=row.details["principal"]*row.details.get("extra_days",0)
                cursor=row.business_date
                principal-=row.details["principal"]
                paid+=row.details["interest"]
                index+=1
            weighted+=principal*(stop-cursor).days
            cursor=stop
            earned=(weighted*bps+divisor//2)//divisor
            buckets[due]=earned-rounded
            rounded=earned
            if day<=due:
                break
        if day<=right or principal==0:
            break
        left=right
        month+=1
    total=sum(buckets.values())
    require(0<=paid<=total and principal>=0)
    for key,value in buckets.items():
        used=min(value,paid)
        buckets[key]-=used
        paid-=used
    previous=sum(value for key,value in buckets.items() if key<day)
    current=sum(buckets.values())-previous
    upcoming=next((key for key,v in buckets.items() if key>day or (key==day and v)),None)
    if not upcoming and principal:
        following=anniversary(start,month+1)
        upcoming=min(following,maturity) if day<maturity else following
    return dict(principal=principal,previous=previous,current=current,earned=total,
                remainder=(weighted*bps+divisor//2)%divisor,divisor=divisor,
                next_due=upcoming if principal and bps else None,buckets=buckets)


def early_quote(db,poll,start,day):
    days=max(0,poll.terms.get("minimum_days",0)-(day-start).days)
    if not days:
        return dict(extra_days=0,factor=0,divisor=1,remainder=0)
    state=schedule(db,poll,day)
    return dict(extra_days=days,factor=days*poll.terms["monthly_rate_bps"],
                divisor=state["divisor"],remainder=state["remainder"])


def extra_interest(quote,portion):
    return (quote["remainder"]+portion*quote["factor"])//quote["divisor"]


def schedule(db,poll,day):
    origin=db.scalar(select(Journal).where(Journal.loan==poll.id,Journal.kind=="disburse"))
    if not origin:
        return None
    payments=db.scalars(select(Journal).where(Journal.loan==poll.id,Journal.kind=="repay")
                        .order_by(Journal.business_date,Journal.id)).all()
    return calculate(origin.business_date,date.fromisoformat(origin.details["due"]),poll.amount,
                     poll.terms["monthly_rate_bps"],day,payments)


def reminders(db,uid):
    """Materialize each in-app event once on access. Hide cleared or superseded notices."""
    day=today()
    active={}
    for poll in db.scalars(select(Request).where(Request.borrower==uid,Request.decision=="approve")):
        if poll.terms["interest"]!="anniversary":
            continue
        state=schedule(db,poll,day)
        if not state or not state["principal"]:
            continue
        due=state["next_due"]
        if due and day<=due<=day+timedelta(days=3):
            active[f"interest:{poll.id}:{due}:soon"]=f"Testing mode · Loan #{poll.id} · Interest due {due}."
        for key,amount in state["buckets"].items():
            if amount and day>key:
                active[f"interest:{poll.id}:{key}:late"]=(
                    f"Testing mode · Loan #{poll.id} · Interest overdue since {key}. Carried forward {money(amount)}.")
    if active:
        existing=set(db.scalars(select(Notice.event_key).where(Notice.recipient==uid,
                                                              Notice.event_key.in_(active))))
        for key in active.keys()-existing:
            notify(db,uid,key,active[key])
        db.flush()
    return list(active.values())
