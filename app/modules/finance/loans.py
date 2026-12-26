"""Synthetic member-only simulator. No policy is enabled by default."""
from datetime import timedelta
from calendar import monthrange
from uuid import uuid4
from decimal import Decimal
from base64 import b64encode, b64decode
from typing import Literal
from pydantic import Field
from sqlalchemy import select, func, table, column
from sqlalchemy.exc import DBAPIError
from app.modules.audit.models import Setting, AuditEvent
from app.modules.operations.archive import seal
from app.modules.contributions.service import audit_setting
from app.modules.identity.inputs import Input
from app.modules.identity.models import User, AdminSlot
from app.modules.identity.security import now, Denied
from .ledger import require, notify, post, today, balances
from .models import Request, Ballot, Journal, Line
from .inputs import Transfer
from .anniversary import schedule,early_quote,extra_interest
from app.modules.contributions.service import IST


class Policy(Input):
    threshold_percent: int = Field(ge=1,le=100)
    deadline_hours: int = Field(gt=0,le=8760)
    interest: Literal["zero","flat_term_bps","daily_simple","anniversary"]
    rate_bps: int = Field(ge=0,le=10000)
    voters: Literal["active_except_borrower"]
    borrowers: Literal["active_members"]
    denominator: Literal["electorate"]
    schedule: Literal["single_maturity_days"]
    rounding: Literal["half_up"]


# Operator-reviewed sandbox configuration only. No browser flag can set this.
APPROVED: Policy | None = None
PLANS=("Monthly Interest Payment","Full Repayment","Flexible Repayment")
SANDBOX=Policy(threshold_percent=50,deadline_hours=24,interest="anniversary",rate_bps=500,
               voters="active_except_borrower",borrowers="active_members",denominator="electorate",
               schedule="single_maturity_days",rounding="half_up")


def policy(db):
    if db.get_bind().dialect.name!="sqlite":
        return None
    return SANDBOX if db.info.get("loan_lab") else APPROVED


def anniversary(day):
    try:
        return day.replace(year=day.year+1)
    except ValueError:
        return day.replace(year=day.year+1,day=28)


def maturity(day,days):
    return min(day+timedelta(days=days),anniversary(day))


def active_request(db,uid,exclude=None):
    for poll in db.scalars(select(Request).where(Request.borrower==uid)):
        if poll.id==exclude or poll.decision=="reject":
            continue
        if not poll.decision or not db.scalar(select(Journal.id).where(
                Journal.loan==poll.id,Journal.kind=="disburse")) or sum(outstanding(db,loan=poll.id)):
            return True
    return False


def vote_counts(db,poll):
    votes=db.scalars(select(Ballot.approve).where(Ballot.poll==poll.id)).all()
    return sum(votes),len(votes),len(poll.electorate)


def eligible(user):
    return bool(user and user.state=="ACTIVE" and user.verified_at and user.decided_at)
RATE_KEY="loans.monthly_rate"
DEFAULT_BPS=500
RATE_VIEW=table("loan_rate_settings",*(column(c.name,c.type) for c in Setting.__table__.columns))


def rate_table(db):
    return RATE_VIEW if db.get_bind().dialect.name=="mysql" else Setting.__table__


def rate_label(bps):
    return f"{bps//100}.{bps%100:02}"


def monthly_rate(db):
    if "monthly_bps" in db.info:
        return db.info["monthly_bps"]
    try:
        settings=rate_table(db)
        value=db.scalar(select(settings.c.value).where(settings.c.name==RATE_KEY))
    except DBAPIError as exc:
        if exc.orig.args[0] in (1142,1143,1146):
            return None
        raise
    return DEFAULT_BPS if value is None else value["bps"]


def configure_rate(db,user,data):
    previous=monthly_rate(db)
    if previous is None:
        raise Denied(503,"Loan settings access is unavailable.")
    bps=int(Decimal(data.percent)*100)
    if previous==bps:
        return
    try:
        settings=rate_table(db)
        key=select(settings.c.id).where(settings.c.name==RATE_KEY)
        uid=db.scalar(key)
        values=dict(value={"bps":bps},updated_by=user.id,updated_at=now())
        if uid is None:
            db.execute(settings.insert().values(name=RATE_KEY,**values))
            uid=db.scalar(key)
        else:
            db.execute(settings.update().where(settings.c.id==uid).values(**values))
        row=Setting(id=uid,name=RATE_KEY,**values)
        audit_setting(db,user,"loans.monthly_rate",row,dict(previous_bps=previous,new_bps=bps))
    except DBAPIError as exc:
        if exc.orig.args[0] in (1142,1143,1146):
            raise Denied(503,"Loan settings cannot be saved with the current database permissions.") from None
        raise


def prorated(principal,bps,start,end):
    """IST [start,end). Round a day's interest before multiplying by the day count."""
    require(end>=start,"Date precedes the last verified repayment or disbursement.")
    total=0
    while start<end and principal and bps:
        days=monthrange(start.year,start.month)[1]
        span=min(days-start.day+1,(end-start).days)
        divisor=10000*days
        total+=span*((principal*bps+divisor//2)//divisor)
        start+=timedelta(days=span)
    return total


def proportional(principal,interest,amount):
    total=principal+interest
    require(0<amount<=total,"Amount exceeds the outstanding balance.")
    share=(amount*interest+total//2)//total
    return amount-share,share


def unposted(db,loan,principal,day):
    poll=db.get(Request,loan)
    if poll and poll.terms["interest"]=="anniversary":
        state=schedule(db,poll,day)
        if not state:
            return 0
        charged=db.scalar(select(func.sum(Journal.amount)).where(Journal.loan==loan,Journal.kind=="charge")) or 0
        require(state["principal"]==principal and state["earned"]>=charged)
        return state["earned"]-int(charged)
    if not poll or poll.terms["interest"]!="daily_simple":
        return 0
    start=db.scalar(select(func.max(Journal.business_date)).where(
        Journal.loan==loan,Journal.kind.in_(("disburse","repay"))))
    return prorated(principal,poll.terms["monthly_rate_bps"],start,day) if start else 0


def outstanding(db,uid=None,loan=None,day=None):
    stmt=(select(Line.account,func.sum(Line.delta)).join(Journal)
          .where(Line.account.in_(("principal","interest_due"))).group_by(Line.account))
    if uid is not None:
        stmt=stmt.where(Journal.member==uid)
    if loan is not None:
        stmt=stmt.where(Journal.loan==loan)
    data=dict(db.execute(stmt).all())
    principal=int(data.get("principal",0))
    extra=unposted(db,loan,principal,day or today()) if loan and principal else 0
    return principal,int(data.get("interest_due",0))+extra


DIRECT="Direct Administrator Approval"
VOTED="Approval After Voting"


def decision_event(db,poll):
    return db.scalar(select(AuditEvent).where(
        AuditEvent.entity=="loan_requests",AuditEvent.entity_id==poll.id,
        AuditEvent.action=="sandbox.decide",AuditEvent.actor==poll.decided_by))


def decision_history(db,poll,admin):
    event=decision_event(db,poll) if poll.decision else None
    method=event.changes["method"] if event else VOTED if poll.decision=="approve" else None
    details=None
    if admin and event:
        details=dict(actor=event.actor,at=event.occurred_at.astimezone(IST),
                     name=seal(db,b64decode(event.changes["name"]),True).decode(),
                     reason=event.changes.get("reason"))
    return dict(method=method,audit=details)


def run(db,user,action,c,admin,proof=None):
    rules=policy(db)
    if not rules or not eligible(user):
        raise Denied(403,"Lending policy is inactive.")
    at=now()
    if action=="request":
        if db.info.get("loan_lab"):
            require(c.note in PLANS,"Select a repayment preference.")
        rate=monthly_rate(db)
        require(rate is not None and c.accept_rate=="confirmed" and c.accepted_rate_bps==rate,
                "Review the current monthly rate and confirm it before submitting.")
        day=at.astimezone(IST).date()
        require(50000<=c.amount<=balances(db)["available"],"Choose at least ₹500 within available funds.")
        require(7<=c.days<=(anniversary(day)-day).days,"Choose 7 days to 12 calendar months.")
        require(not active_request(db,user.id),"A loan or application is already open.")
        voters=list(db.scalars(select(User.id).where(User.state=="ACTIVE",User.verified_at.is_not(None),User.decided_at.is_not(None),
                                                        User.id!=user.id)))
        require(voters,"No eligible voters.")
        terms=dict(rules.model_dump(),days=c.days,purpose=c.purpose,plan=c.note,
                   monthly_rate_bps=rate,rate_accepted_at=at.isoformat(),
                   monthly_basis="outstanding_principal",compounding=False)
        terms["rate_bps"]=rate if rules.interest in ("daily_simple","anniversary") else rules.rate_bps
        if rules.interest=="anniversary":
            terms.update(minimum_days=7,minimum_basis="retired_principal",
                         day_count="actual_anniversary_IST",rounding="period_half_up",
                         overdue="continue_without_penalty",allocation="explicit_oldest_interest",
                         schedule="monthly_interest_fixed_maturity")
        if rules.interest=="daily_simple":
            terms.update(day_count="actual_month_IST",rounding="daily_half_up",
                         overdue="continue_without_penalty",allocation="proportional_interest_half_up")
        poll=Request(borrower=user.id,key="TF-"+uuid4().hex.upper(),amount=c.amount,terms=terms,
                     electorate=voters,created_at=at,closes_at=at+timedelta(hours=rules.deadline_hours))
        db.add(poll)
        db.flush()
        for uid in voters:
            notify(db,uid,f"poll:{poll.id}",f"Testing mode · Loan vote #{poll.id} opened.")
        return
    poll=db.scalar(select(Request).where(Request.id==c.target).with_for_update())
    require(poll and poll.borrower!=user.id)
    if action=="vote":
        require(user.id in poll.electorate and poll.created_at<=at<poll.closes_at and not poll.decision)
        require(not db.scalar(select(Ballot.id).where(Ballot.poll==poll.id,Ballot.voter==user.id)))
        db.add(Ballot(poll=poll.id,voter=user.id,approve=c.choice=="approve",cast_at=at))
        return
    if not admin:
        raise Denied()
    if action in ("decide","direct_approve"):
        direct=action=="direct_approve"
        if direct and not db.info.get("loan_lab"):
            raise Denied()
        require(at>=poll.created_at and not poll.decision)
        choice="approve" if direct else c.choice
        votes,_,total=vote_counts(db,poll)
        passed=total>0 and votes*100>=total*poll.terms["threshold_percent"]
        if choice=="approve":
            if not direct:
                require(at>=poll.closes_at and passed,"Voting must close and reach the threshold.")
            start=poll.created_at.astimezone(IST).date()
            require(poll.amount>=50000 and 7<=poll.terms["days"]<=(anniversary(start)-start).days)
            require(eligible(db.get(User,poll.borrower)) and not active_request(db,poll.borrower,poll.id))
            require(poll.amount<=balances(db)["available"],"Insufficient available funds.")
        method=DIRECT if direct else VOTED if choice=="approve" else "Rejected"
        poll.decision,poll.decided_by,poll.decided_at=choice,user.id,at
        changes=dict(method=method,yes=votes,electorate=total,
                     name=b64encode(seal(db,f"{user.first} {user.last}".encode())).decode())
        if direct:
            changes["reason"]=c.reason.strip()
        db.add(AuditEvent(actor=user.id,action="sandbox.decide",entity="loan_requests",
                          entity_id=poll.id,request_key=poll.key,changes=changes,occurred_at=at))
        recipients={poll.borrower}
        if direct:
            recipients.update(db.scalars(select(User.id).where(
                User.id.in_(poll.electorate),User.state=="ACTIVE")))
        for uid in recipients:
            notify(db,uid,f"decision:{poll.id}",f"Testing mode · Loan #{poll.id} · {method}. Voting closed.")
        return
    require(poll.decision=="approve" and poll.decided_by and poll.decided_by!=poll.borrower)
    if poll.decided_at<poll.closes_at:
        event=decision_event(db,poll)
        require(db.info.get("loan_lab") and event and event.changes["method"]==DIRECT)
    origin=db.scalar(select(Journal).where(Journal.loan==poll.id,Journal.kind=="disburse"))
    if action=="disburse":
        require(not origin and eligible(db.get(User,poll.borrower))
                and not active_request(db,poll.borrower,poll.id))
        if db.info.get("loan_lab"):
            require(isinstance(c,Transfer) and c.asset=="bank","Use the synthetic bank transfer form.")
        t=poll.terms
        interest=(poll.amount*t["rate_bps"]+5000)//10000 if t["interest"]=="flat_term_bps" else 0
        details=dict(interest=interest,asset=c.asset)
        day=today()
        if c.asset=="bank":
            require(isinstance(c,Transfer) and c.amount==poll.amount and c.member==poll.borrower,
                    "Confirm the approved member and exact loan amount.")
            require(poll.decided_at.astimezone(IST).date()<=c.day<=day,
                    "Transfer must be on or after approval and not in the future.")
            from .upi_models import Submission
            from .models import Entry
            require(not db.scalar(select(Submission.id).where(Submission.utr==c.ref)))
            statement=db.scalar(select(Entry).where(Entry.ref==c.ref))
            require(not statement or (not statement.matched and statement.delta==-poll.amount
                                      and statement.booked_on==c.day))
            day=c.day
            details.update(method=c.method,manual=True)
            if proof:
                details["proof"]=b64encode(proof).decode("ascii")
        require(balances(db)["available"]>=poll.amount)
        details["due"]=maturity(day,t["days"]).isoformat()
        posted=post(db,user,action,f"loan:{poll.id}",c.asset.upper()+":"+c.ref,day,
             {"principal":poll.amount,c.asset:-poll.amount},
             details,
             member=poll.borrower,loan=poll.id)
        if c.asset=="bank" and statement:
            from .ledger import match
            match(db,statement,posted)
        if interest:
            post(db,user,"charge",f"charge:{poll.id}",f"TERM:{poll.id}",day,
                 {"interest_due":interest,"accrued":-interest},{},member=poll.borrower,loan=poll.id)
    elif action=="repay":
        require(origin and c.day>=origin.business_date)
        if c.asset=="bank":
            from .models import Entry
            statement=db.scalar(select(Entry).where(Entry.ref==c.ref))
            require(statement and not statement.matched and statement.delta==c.amount and
                    statement.booked_on==c.day,"Verify the simulated credit independently.")
        record_repayment(db,user,poll,c,statement if c.asset=="bank" else None)
    elif action=="undo_repayment":
        receipt=db.scalar(select(Journal).where(Journal.id==c.link,Journal.loan==poll.id,
                                                  Journal.kind=="repay"))
        require(receipt)
        opposite={l.account:-l.delta for l in db.scalars(select(Line).where(Line.journal==receipt.id))}
        post(db,user,"repayment reversal",f"undo:{receipt.id}",receipt.details["asset"].upper()+":"+c.ref,
             today(),opposite,dict(reason=c.note,received=receipt.amount),parent=receipt.id,
             member=poll.borrower,loan=poll.id)
    else:
        raise Denied()


def split_payment(poll,principal,interest,amount,mode,quote):
    require(0<amount<=principal+interest+extra_interest(quote,principal),"Amount exceeds the outstanding balance.")
    if poll.terms["interest"]!="anniversary":
        require(mode is None,"Use the original loan terms.")
        return proportional(principal,interest,amount)
    if mode=="interest":
        require(amount<=interest,"Interest payment exceeds accrued interest.")
        return 0,amount
    # Invert the monotone total using integer arithmetic. Reject totals between
    # valid paise quotes instead of silently changing the interest component.
    if quote["factor"]:
        low,high=0,principal
        while low<high:
            mid=(low+high)//2
            if mid+interest+extra_interest(quote,mid)<amount:
                low=mid+1
            else:
                high=mid
        interest+=extra_interest(quote,low)
        require(amount==low+interest,"Check the selected principal and minimum interest.")
    if mode=="full":
        require(amount==principal+interest,"Full payment must settle the balance.")
    else:
        require(mode=="custom" and amount>interest,"Cover interest and select a positive principal amount.")
    return amount-interest,interest


def record_repayment(db,user,poll,c,statement,order_id=None,mode=None,cash_details=None):
    due_principal,due_interest=outstanding(db,loan=poll.id,day=c.day)
    start=db.scalar(select(Journal.business_date).where(Journal.loan==poll.id,Journal.kind=="disburse"))
    quote=early_quote(db,poll,start,c.day)
    principal,interest=split_payment(poll,due_principal,due_interest,c.amount,mode,quote)
    extra=extra_interest(quote,principal)
    due_interest+=extra
    accrued=unposted(db,poll.id,due_principal,c.day)+extra
    if accrued:
        basis="anniversary" if mode else "daily"
        post(db,user,"charge",basis+":"+c.ref,basis.upper()+":"+c.ref,c.day,
             {"interest_due":accrued,"accrued":-accrued},
             {"rate_bps":poll.terms["monthly_rate_bps"],"through_exclusive":c.day.isoformat()},
             loan=poll.id,member=poll.borrower)
    require(principal+interest==c.amount and 0<=principal<=due_principal and 0<=interest<=due_interest,
            "The split must equal the verified amount without exceeding either outstanding balance.")
    lines={c.asset:c.amount,"principal":-principal,"interest_due":-interest,
           "accrued":interest,"interest":-interest}
    receipt=post(db,user,"repay","repay:"+c.ref,c.asset.upper()+":"+c.ref,c.day,
         {k:v for k,v in lines.items() if v},dict(principal=principal,interest=interest,
         received=c.amount,asset=c.asset,method="CASH" if cash_details else "UPI" if order_id else c.asset,
         extra_days=quote["extra_days"] if principal else 0,minimum_adjustment=extra,
         mode=mode or "proportional",**(cash_details or {})),member=poll.borrower,loan=poll.id,order_id=order_id)
    if c.asset=="bank":
        from .ledger import match
        match(db,statement,receipt)
    return receipt
