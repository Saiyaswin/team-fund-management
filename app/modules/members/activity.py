"""Read-only contribution activity, independent of account and role state."""
from sqlalchemy import select,func,case
from app.modules.contributions.models import Settlement,Obligation,Cycle
from app.modules.contributions.service import IST
from app.modules.finance.models import Journal,Split
from app.modules.finance.ledger import today


def classify(db,rows,scope):
    day=today()
    latest={}
    for row in rows:
        approved=row.pop("approved")
        if approved:
            latest[row["id"]]=approved.astimezone(IST).date()
    for uid,paid in qualifying_dates(db,list(latest),day):
        if paid<=day:
            latest[uid]=max(latest[uid],paid)
    result=[]
    for row in rows:
        last=latest.get(row["id"])
        row["activity"]=None
        if last:
            try:
                cutoff=last.replace(year=last.year+1)
            except ValueError:  # February 29
                cutoff=last.replace(year=last.year+1,day=28)
            row["activity"]="inactive" if day>=cutoff else "active"
        if scope=="all" or row["activity"]==scope:
            result.append(row)
    return result


def qualifying_dates(db,ids,day):
    if not ids:
        return
    historical=(select(Obligation.member,Settlement.paid_at).join_from(Settlement,Obligation)
                .where(Obligation.member.in_(ids),Settlement.amount>0))
    for uid,paid in db.execute(historical):
        yield uid,paid.astimezone(IST).date()
    # Match refunds to the original receipt, never to another payment on the same month.
    receipt=func.coalesce(Journal.parent,Journal.id)
    net=(select(Journal.member,func.min(Journal.business_date))
         .where(Journal.member.in_(ids),Journal.business_date<=day,
                Journal.kind.in_(("collection","refund")))
         .group_by(Journal.member,receipt).having(func.sum(
             case((Journal.kind=="refund",-Journal.amount),else_=Journal.amount))>0))
    yield from db.execute(net)
    yield from db.execute(select(Journal.member,Journal.business_date).where(
        Journal.member.in_(ids),Journal.kind=="advance",Journal.business_date<=day))
    yield from db.execute(select(Journal.member,Cycle.month).select_from(Journal)
        .join(Split,Split.journal==Journal.id).join(Obligation,Obligation.id==Split.obligation_id)
        .join(Cycle,Cycle.id==Obligation.cycle_id).where(Journal.kind=="advance allocation",
            Journal.member.in_(ids),Split.amount>0,Journal.business_date<=day,Cycle.month<=day))
