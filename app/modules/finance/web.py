from datetime import date,timedelta
from typing import Literal
from fastapi import Request as HTTPRequest, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.modules.identity import service as auth
from app.modules.identity.web import db_for, actor, payload, reauthenticate
from app.modules.identity.security import Denied
from app.modules.contributions.service import history
from app.modules.contributions.service import IST
from . import ledger, loans, teampay, upi, upi_web, loan_lab
from .anniversary import reminders
from .inputs import SCHEMAS
from .models import Journal, Order, Split, Notice, Review, Entry, Request, Line, Ballot

DEST=dict(order="/teampay",verify="/teampay",refund="/teampay",expense="/expenses",
          correct="/expenses",reverse="/expenses",vote="/voting",request="/loans",
          decide="/loans",direct_approve="/loans",disburse="/loans",repay="/loans",undo_repayment="/loans")
PUBLIC={"order","request","vote"}
STAFF={"expenses","ledger"}


def primary(db,user):
    slot=auth.slot_for(db,user.id)
    return bool(slot and slot.is_primary)


def routes(api):
    upi_web.install(api)
    def endpoint(action,schema):
        async def parse(request: HTTPRequest):
            return await payload(request,schema,sensitive=action=="loan_rate")

        def save(request: HTTPRequest,c=Depends(parse)):
            try:
                if action in ("request","vote","decide","direct_approve","disburse","repay","undo_repayment"):
                    with loan_lab.session(request) as (db,user):
                        if db.info.get("loan_lab") and action in ("repay","undo_repayment","disburse"):
                            raise Denied()
                        loans.run(db,user,action,c,bool(upi.slot_for(db,user.id)))
                        if action not in ("decide","direct_approve"):
                            auth.audit(db,"sandbox."+action,user,user.id)
                        db.flush()
                    return {"next":DEST[action]}
                with db_for(request) as db:
                    ledger.lock(db)
                    user=actor(request,db)
                    admin=primary(db,user)
                    if action not in PUBLIC and not admin and not (action=="verify" and auth.slot_for(db,user.id)):
                        raise Denied()
                    if action=="loan_rate":
                        reauthenticate(request,db,user)
                        loans.configure_rate(db,user,c)
                    elif action=="order":
                        teampay.create(db,user,c,admin)
                    elif action=="verify":
                        teampay.verify(db,user,c)
                    elif action=="refund":
                        teampay.refund(db,user,c)
                    else:
                        ledger.manage(db,user,action,c)
                    if action!="loan_rate":
                        auth.audit(db,"sandbox."+action,user,user.id)
                    db.flush()
            except IntegrityError:
                raise Denied(409,"Conflict. Check existing records before retrying.") from None
            return {"next":"/loans" if action=="loan_rate" else DEST.get(action,"/ledger")}

        api.add_api_route("/sandbox/"+action,save,methods=["POST"],name="sandbox_"+action)

    for action,schema in SCHEMAS.items():
        endpoint(action,schema)

    @api.get("/expenses/{uid}/receipt")
    def receipt(request: HTTPRequest,uid:int):
        with db_for(request) as db:
            if not primary(db,actor(request,db)):
                raise Denied()
            record=ledger.find(db,Journal,uid)
            if record.kind!="expense" or not record.details.get("receipt"):
                raise Denied(404,"No receipt.")
            return Response(record.details["receipt"],media_type="text/plain",
                            headers={"Content-Disposition":'attachment; filename="receipt.txt"'})


def context(db,user,admin,name):
    if name in STAFF and not admin:
        raise Denied()
    result=dict(officer=admin,day=ledger.today(),destination=teampay.DESTINATION,
                lending=bool(loans.policy(db)))
    if name in ("member","admin","ledger","loans"):
        result["balance"]=ledger.balances(db)
    if name in ("member","admin","notifications"):
        result["alerts"]=db.scalars(select(Notice.message).where(Notice.recipient==user.id,
                                    ~Notice.event_key.startswith("interest:"))
                                    .order_by(Notice.id.desc())).all()
        if db.info.get("loan_lab"):
            # Render historical test notices without rewriting their stored text.
            messages=[]
            for message in result["alerts"]:
                if not message.startswith("Testing mode · "):
                    message=message.removeprefix("Sandbox ")
                    if message.startswith("vote #"):
                        message="Loan "+message
                    message="Testing mode · "+message[:1].upper()+message[1:]
                messages.append(message)
            result["alerts"]=reminders(db,user.id)+messages
    if name=="notifications":
        lab=bool(db.info.get("loan_lab"))
        entries=db.scalars(select(Notice).where(Notice.recipient==user.id)
                           .order_by(Notice.created_at.desc(),Notice.id.desc()))
        result["messages"]=[]
        for n in entries:
            if n.event_key.startswith("interest:") and n.message not in result["alerts"]:
                continue
            message=n.message
            if lab and not message.startswith("Testing mode"):
                message="Testing mode "+message.removeprefix("Sandbox ")
            result["messages"].append(dict(time=n.created_at.astimezone(IST),text=message,
                key=("lab" if lab else "fund")+str(n.id)))
    if name=="teampay":
        result.update(upi.context(db,user))
        stmt=select(Order).outerjoin(Journal,Order.id==Journal.order_id).where(Journal.id.is_(None),Order.method.not_in(("DIRECT_UPI","CASH_CLAIM")))
        receipts=select(Journal).where(Journal.kind.in_(("collection","advance","refund","repay","repayment reversal")))
        if not result["reviewer"]:
            stmt=stmt.where(Order.member==user.id)
        if not admin:
            receipts=receipts.where(Journal.member==user.id)
        result.update(orders=db.scalars(stmt.order_by(Order.id.desc())).all(),
                      receipts=db.scalars(receipts.order_by(Journal.id.desc())).all(),
                      intent=teampay.SandboxUPI.intent,
                      choices=[r for r in history(db,None if admin else user.id) if r["pending"]])
        result["splits"]={j.id:db.scalars(select(Split).where(Split.journal==j.id)).all()
                          for j in result["receipts"]}
    if name=="expenses":
        result.update(expenses=db.scalars(select(Journal).where(Journal.kind.in_(("expense","expense reversal","history expense","history expense reversal")))
                                           .order_by(Journal.id.desc())).all(),
                      reviews=db.scalars(select(Review)).all())
    if name=="ledger":
        result.update(entries=db.scalars(select(Entry).order_by(Entry.id.desc())).all(),
                      lines=db.execute(select(Journal,Line).join(Line).order_by(Journal.id.desc())).all())
    if name in ("loans","voting"):
        reviewer=bool(upi.slot_for(db,user.id))
        at=loans.now()
        result.update(loan_admin=reviewer,lab=bool(db.info.get("loan_lab")),
                      first_deadline=result["day"]+timedelta(days=7),
                      last_deadline=loans.anniversary(result["day"]),
                      blocked=loans.active_request(db,user.id))
        polls=[]
        stmt=select(Request)
        if name=="loans":
            result.update(monthly_bps=loans.monthly_rate(db),rate_label=loans.rate_label,repayment_plans=loans.PLANS)
            result["receiver"]=upi.receiver_view(db) if loans.policy(db) else None
            if db.info.get("loan_lab"):
                result.update(upi.context(db,user))
            if not reviewer:
                stmt=stmt.where(Request.borrower==user.id)
        for r in db.scalars(stmt):
            owns=reviewer or r.borrower==user.id
            if name=="loans" and not owns:
                continue
            if name=="voting" and user.id not in r.electorate:
                continue
            view=dict(id=r.id,amount=r.amount,days=r.terms["days"],deadline=r.closes_at,
                      threshold=r.terms["threshold_percent"],decision=r.decision)
            yes,cast,total=loans.vote_counts(db,r)
            view.update(yes=yes,cast=cast,total=total,percent=f"{yes*100/total:.2f}" if total else "0",
                        passed=total>0 and yes*100>=total*r.terms["threshold_percent"],
                        remaining=max(0,int((r.closes_at-at).total_seconds())),
                        closed=bool(r.decision) or at>=r.closes_at,ref=r.key,
                        deadline=min(r.decided_at or r.closes_at,r.closes_at).astimezone(IST))
            view.update(loans.decision_history(db,r,reviewer and name=="loans"))
            if name=="loans":
                origin=db.scalar(select(Journal).where(Journal.loan==r.id,Journal.kind=="disburse"))
                principal,interest=loans.outstanding(db,loan=r.id)
                due=origin.details["due"] if origin else None
                view.update(borrower=r.borrower,terms=r.terms,principal=principal,interest=interest,
                            approved_on=r.decided_at.astimezone(IST).date() if r.decided_at else None,
                            proof=origin.id if reviewer and origin and origin.details.get("proof") else None,
                            pending=upi.pending_loan(db,user.id,r.id) if origin and owns else False,
                            due=due,overdue=bool(due and principal+interest and date.fromisoformat(due)<ledger.today()),
                            repayments=db.scalars(select(Journal).where(Journal.loan==r.id,Journal.kind.in_(("repay","repayment reversal")))).all())
                view["repaid"]=sum(-j.amount if j.parent else j.amount for j in view["repayments"])
                if origin:
                    view["quote"]=loans.early_quote(db,r,origin.business_date,result["day"])
                    view["payoff_interest"]=interest+loans.extra_interest(view["quote"],principal)
                    elapsed=(result["day"]-origin.business_date).days
                    view.update(disbursed=origin.business_date,elapsed=elapsed,
                                chargeable=max(elapsed,r.terms.get("minimum_days",0)))
                    if r.terms["interest"]=="anniversary":
                        view["schedule"]=loans.schedule(db,r,ledger.today())
            else:
                view["voted"]=db.scalar(select(Ballot.id).where(Ballot.poll==r.id,Ballot.voter==user.id))
            polls.append(view)
        result["polls"]=polls
    return result
