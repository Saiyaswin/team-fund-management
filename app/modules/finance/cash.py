"""Administrator cash vouchers. Only simulated loans use the separate local engine."""
from datetime import date
from decimal import Decimal
import hmac
import secrets
from typing import Literal,Annotated

from fastapi import Depends,Request,Query
from pydantic import Field
from sqlalchemy import select,func,or_
from sqlalchemy.exc import IntegrityError

from app.modules.audit.models import AuditEvent
from app.modules.contributions import service as fund
from app.modules.identity.inputs import Input
from app.modules.identity.models import User
from app.modules.identity.security import Denied
from app.modules.identity.service import slot_for
from app.modules.identity.web import actor,db_for,page,payload
from . import advances,inputs,ledger,loan_lab,loans,teampay,upi
from .models import CashSubmission,Journal,Order,Request as Loan
from .upi_models import Submission

Rupees=Annotated[str,Field(pattern=r"^[0-9]{1,16}(\.[0-9]{1,2})?$")]


class Cash(Input):
    member:inputs.Amount
    kind:Literal["monthly","advance","loan"]
    voucher:str=Field(pattern="^[a-f0-9]{32}$")
    day:date
    amount:Rupees
    parts:dict[str,Rupees]=Field(default_factory=dict,max_length=100)
    loan:inputs.Amount | None=None
    mode:Literal["interest","full","custom"] | None=None
    remarks:str=Field(default="",max_length=500)
    received:Literal["confirmed"]


def paise(value):
    return int(Decimal(value)*100)


def member_receipts(db,uid,year,period,method):
    if method and method not in ("CASH","CASH advance"):
        return []
    rows=db.scalars(select(Journal).where(Journal.member==uid,Journal.kind.in_(("collection","advance")),
        Journal.business_date.between(date(year,1,1),date(year,12,31)),
        Journal.evidence.startswith("CASH:")).order_by(Journal.id.desc()))
    return [r for r in rows if r.details.get("cash_ref") and (not period or r.business_date.month==period)
            and (method!="CASH advance" or r.kind=="advance")]


def authorize(db,user):
    slot=slot_for(db,user.id)
    if not slot:
        raise Denied()
    return slot


def choices(db,member,kind,day):
    if kind=="advance":
        return {str(r["month"]):(r["month"],r["amount"]) for r in advances.options(db,member)}
    if kind=="monthly":
        groups=db.scalars(select(Order.items).join(Submission,Submission.order_id==Order.id)
                          .where(Submission.member==member.id,Submission.status=="PENDING"))
        pending={item["id"] for group in groups for item in group if "id" in item}
        reserved=advances.pending_months(db,member.id)
        return {str(r["id"]):(r["month"],r["pending"]) for r in fund.history(db,member.id)
                if r["pending"]>0 and r["id"] not in pending and r["month"] not in reserved
                and r["month"]<=day}
    if not db.info.get("loan_lab"):
        raise Denied()
    result={}
    for poll in db.scalars(select(Loan).where(Loan.borrower==member.id,Loan.decision=="approve")):
        start=db.scalar(select(Journal.business_date).where(Journal.loan==poll.id,Journal.kind=="disburse"))
        latest=db.scalar(select(func.max(Journal.business_date)).where(Journal.loan==poll.id,Journal.kind=="repay"))
        if not start or day<(latest or start) or upi.pending_loan(db,member.id,poll.id):
            continue
        principal,interest=loans.outstanding(db,loan=poll.id,day=day)
        if principal+interest:
            quote=loans.early_quote(db,poll,start,day)
            result[str(poll.id)]=dict(principal=principal,interest=interest,
                payoff=principal+interest+loans.extra_interest(quote,principal),
                modern=poll.terms["interest"]=="anniversary",**quote)
    return result


def voucher(request,db,admin,member,kind,day,options):
    # Bind retries to one balance snapshot, including concurrent submissions by other staff.
    latest=db.scalar(select(func.max(Journal.id)).where(Journal.member==member.id))
    snapshot=(admin.id,member.id,kind,day,latest,sorted(options.items()))
    return hmac.digest(request.app.state.security.key,repr(snapshot).encode(),"sha256").hex()[:32]


def record(request,db,admin,member,data):
    require=ledger.require
    require(member and loans.eligible(member) and member.decided_at.astimezone(fund.IST).date()<=data.day<=ledger.today(),
            "Check the member and cash receipt date.")
    amount=paise(data.amount)
    require(amount>0,"Enter the actual amount received.")
    options=choices(db,member,data.kind,data.day)
    expected=voucher(request,db,admin,member,data.kind,data.day,options)
    require(hmac.compare_digest(expected,data.voucher),"Balances changed or payment already recorded. Reload before continuing.")
    ref="C-"+expected.upper()
    details=dict(cash_ref=ref,remarks=data.remarks.strip(),entered_by=admin.id)
    if data.kind=="loan":
        if admin.id==member.id:
            raise Denied()
        info=options.get(str(data.loan))
        require(info and not data.parts and (bool(data.mode)==info["modern"]))
        poll=db.get(Loan,data.loan)
        payment=inputs.Repay(target=poll.id,ref=ref,asset="cash",day=data.day,amount=amount,checked="confirmed")
        receipt=loans.record_repayment(db,admin,poll,payment,None,mode=data.mode,cash_details=details)
    else:
        require(not data.loan and not data.mode and data.parts)
        items=allocations(db,member,data,options)
        details.update(asset="cash",method="CASH")
        if data.kind=="monthly":
            details["months"]=[dict(month=str(options[str(item["id"])][0]),amount=item["amount"]) for item in items]
            order=teampay.create(db,admin,inputs.Order(member=member.id,method="CASH",
                ref=ref,amount=amount,items=[dict(id=i["id"],amount=i["amount"]) for i in items]),True)
            receipt=teampay.post_collection(db,admin,order,"cash",ref,data.day,details,None)
        else:
            order=Order(member=member.id,entered_by=admin.id,key=ref,method="CASH",amount=amount,
                        items=items,created_at=ledger.now())
            db.add(order)
            db.flush()
            receipt=advances.post_advance(db,admin,order,"cash",ref,data.day,details)
    name=f"{admin.first} {admin.last}"
    if db.info.get("loan_lab"):
        from base64 import b64encode
        name=b64encode(upi.seal(db,name.encode())).decode()
    db.add(AuditEvent(actor=admin.id,entity="journals",entity_id=receipt.id,action="cash."+data.kind,
        request_key=ref,occurred_at=receipt.posted_at,changes=dict(member=member.id,amount=amount,
            received_on=str(data.day),confirmed=True,**({"encrypted_name":name} if db.info.get("loan_lab")
                                                       else {"administrator":name}))))
    db.flush()
    return receipt.id


class Claim(Input):
    kind:Literal["monthly","advance"]
    amount:Rupees
    parts:dict[str,Rupees]=Field(min_length=1,max_length=100)
    day:date
    recipient:inputs.Amount
    remarks:str=Field(default="",max_length=500)


class Review(inputs.Target):
    decision:Literal["approve","reject"]
    received:Literal["confirmed"]|None=None
    reason:str=Field(default="",max_length=500)


class Deposit(inputs.Ref):
    rupees:Rupees
    receiver:inputs.Amount
    day:date
    checked:Literal["confirmed"]
    remarks:str=Field(default="",max_length=500)
    width:int=0
    height:int=0


def panel(db,user,slot,name):
    admins=dict(db.execute(select(User.id,User.first+" "+User.last).join(
        ledger.AdminSlot,ledger.AdminSlot.user_id==User.id).where(User.state=="ACTIVE")).all())
    result=dict(cash_admins=admins)
    stmt=select(CashSubmission,Order,Journal.id).join(Order,Order.id==CashSubmission.order_id).outerjoin(
        Journal,Journal.order_id==Order.id).order_by(CashSubmission.id.desc())
    if slot:
        result["cash_queue"]=db.execute(stmt.where(CashSubmission.status=="PENDING")).all()
        if name=="admin":
            result.update(bank_target=upi.receiver_view(db),deposits=db.scalars(select(Journal).where(
                Journal.kind=="deposit").order_by(Journal.id.desc()).limit(10)).all())
    if name=="teampay":
        result.update(my_claims=db.execute(stmt.where(Order.member==user.id)).all(),
                      cash_options={k:choices(db,user,k,ledger.today()) for k in ("monthly","advance")})
    return result


def allocations(db,member,data,options):
    amount=paise(data.amount)
    items=[]
    for key,value in data.parts.items():
        part=paise(value)
        ledger.require(key in options and 0<part<=options[key][1],"Check selected months and amounts.")
        month=str(options[key][0])
        items.append(dict(amount=part,month=month,**({"id":int(key)} if data.kind=="monthly" else {})))
    ledger.require(0<amount<=2**63-1 and sum(i["amount"] for i in items)==amount,
                   "Selected months must total the cash received.")
    duplicate(db,member.id,data.day,amount,items)
    return items


def duplicate(db,uid,day,amount,items):
    months={i["month"] for i in items}
    for receipt in db.scalars(select(Journal).where(Journal.member==uid,Journal.business_date==day,
            Journal.kind.in_(("advance","collection")),Journal.amount==amount,Journal.evidence.startswith("CASH:"))):
        prior=receipt.details.get("months")
        ledger.require(prior and months.isdisjoint(i["month"] for i in prior),
                       "Possible duplicate cash receipt. Check payment history.")


def submit(db,user,data):
    ledger.require(loans.eligible(user) and user.decided_at.astimezone(fund.IST).date()<=data.day<=ledger.today())
    ledger.require(user.id!=data.recipient and slot_for(db,data.recipient)
                   and db.get(User,data.recipient).state=="ACTIVE","Select a current administrator.")
    items=allocations(db,user,data,choices(db,user,data.kind,data.day))
    order=Order(member=user.id,entered_by=user.id,key="C-"+secrets.token_hex(16).upper(),
                method="CASH_CLAIM",amount=paise(data.amount),items=items,created_at=ledger.now())
    db.add(order)
    db.flush()
    claim=CashSubmission(order_id=order.id,recipient=data.recipient,day=data.day,
                         remarks=data.remarks.strip(),status="PENDING")
    db.add(claim)
    db.flush()
    audit(db,user,"submitted",claim.id,order.key,recipient=data.recipient)


def audit(db,user,action,target,key,**changes):
    db.add(AuditEvent(actor=user.id,entity="journals" if action=="deposit" else "cash_submissions",
        entity_id=target,action="cash."+action,request_key=key,occurred_at=ledger.now(),
        changes=dict(administrator=f"{user.first} {user.last}",**changes) if action!="submitted" else changes))


def review(db,user,data):
    authorize(db,user)
    claim=ledger.find(db,CashSubmission,data.target)
    order=ledger.find(db,Order,claim.order_id)
    if order.member==user.id:
        raise Denied()
    ledger.require(claim.status=="PENDING" and order.method=="CASH_CLAIM")
    claim.reviewer=user.id
    claim.reviewed_at=ledger.now()
    if data.decision=="reject":
        ledger.require(data.reason.strip(),"Enter a reason.")
        claim.status="REJECTED"
        claim.reason=data.reason.strip()
        ledger.notify(db,order.member,order.key,"Cash payment rejected · "+claim.reason)
    else:
        ledger.require(data.received=="confirmed" and not data.reason.strip() and loans.eligible(db.get(User,order.member)))
        duplicate(db,order.member,claim.day,order.amount,order.items)
        claim.status="APPROVED"
        db.flush()
        details=dict(asset="cash",method="CASH",cash_ref=order.key,entered_by=user.id,
                     recipient=claim.recipient,remarks=claim.remarks,months=order.items,claim=claim.id)
        if "id" in order.items[0]:
            teampay.check_items(db,order.member,order.items)
            teampay.post_collection(db,user,order,"cash",order.key,claim.day,details,None)
        else:
            advances.post_advance(db,user,order,"cash",order.key,claim.day,details)
    audit(db,user,claim.status.lower(),claim.id,order.key,member=order.member,amount=order.amount)


def deposit(db,user,data,raw=b''):
    from base64 import b64encode
    authorize(db,user)
    target=upi.receiver_view(db)
    ledger.require(target and target["live"] and target["id"]==data.receiver,"Confirm the designated receiving account.")
    amount=paise(data.rupees)
    ledger.require(0<amount<=ledger.balances(db)["cash"],"Check available cash.")
    details=dict(receiver=data.receiver,remarks=data.remarks.strip(),confirmed=True,
                 administrator=f"{user.first} {user.last}")
    if raw or data.width or data.height:
        details["deposit_proof"]=b64encode(upi.seal(db,upi.png(data.width,data.height,raw))).decode()
    row=ledger.post(db,user,"deposit","deposit:"+data.ref,"BANK:"+data.ref,data.day,
                    {"cash":-amount,"bank":amount},details)
    statement=db.scalar(select(ledger.Entry).where(ledger.Entry.ref==data.ref))
    if statement:
        ledger.match(db,statement,row)
    audit(db,user,"deposit",row.id,row.event_key,amount=amount,receiver=data.receiver)


def install(app,api,labels):
    @api.get("/sandbox/deposit/{uid}/proof")
    def deposit_proof(request:Request,uid:int):
        from base64 import b64decode
        from fastapi import Response
        if request.app.state.production:
            raise Denied()
        with db_for(request) as db:
            authorize(db,actor(request,db))
            row=ledger.find(db,Journal,uid)
            if row.kind!="deposit" or not row.details.get("deposit_proof"):
                raise Denied()
            return Response(upi.seal(db,b64decode(row.details["deposit_proof"]),True),media_type="image/png",
                            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

    def endpoint(path,schema,handler):
        async def parse_action(request:Request):
            if schema is Deposit and request.headers.get("content-type")=="application/octet-stream":
                from .upi_web import pixels
                return await pixels(request,schema)
            return (await payload(request,schema),)
        def execute(request:Request,args=Depends(parse_action)):
            if request.app.state.production:
                raise Denied()
            try:
                with db_for(request) as db:
                    ledger.lock(db)
                    user=actor(request,db)
                    handler(db,user,*args)
                    db.flush()
            except IntegrityError:
                raise Denied(409,"Conflict. Check existing records.") from None
            return {"next":"/admin" if schema is Deposit else "/teampay"}
        api.add_api_route("/sandbox/"+path,execute,methods=["POST"],name="cash_"+handler.__name__)
    endpoint("cash-submit",Claim,submit)
    endpoint("cash-review",Review,review)
    endpoint("deposit",Deposit,deposit)

    @app.get("/cash",include_in_schema=False)
    def screen(request:Request,member:int=Query(0,ge=0,lt=2**63),q:str=Query("",max_length=80),
               day:date|None=None,receipt:int=Query(0,ge=0,lt=2**63),simulation:bool=False):
        if request.app.state.production:
            raise Denied()
        with db_for(request) as db:
            user=actor(request,db)
            slot=authorize(db,user)
            day=day or ledger.today()
            ctx=dict(workspace=True,labels=labels,user=user,slot=slot,officer=slot.is_primary,
                     money=fund.money,cash_page=True,q=q,day=day,current_day=ledger.today(),options={},tokens={})
            if receipt:
                def read(store):
                    row=store.get(Journal,receipt)
                    if not row or row.actor!=user.id or not row.details.get("cash_ref"):
                        raise Denied()
                    ctx.update(cash_receipt=row,simulation=simulation)
                if simulation:
                    if not hasattr(request.app.state,"loan_engine"):
                        raise Denied()
                    with loan_lab.workspace(request,db,user) as lab:
                        read(lab)
                else:
                    read(db)
            elif member:
                target=db.get(User,member)
                if not loans.eligible(target):
                    raise Denied()
                ctx.update(target=target,first_day=target.decided_at.astimezone(fund.IST).date())
                def offer(store,kind):
                    options=choices(store,target,kind,day)
                    ctx["options"][kind]=options
                    ctx["tokens"][kind]=voucher(request,store,user,target,kind,day,options)
                offer(db,"monthly")
                offer(db,"advance")
                if member!=user.id and hasattr(request.app.state,"loan_engine") and day<=ledger.today():
                    with loan_lab.workspace(request,db,user) as lab:
                        offer(lab,"loan")
            else:
                stmt=select(User.id,User.first,User.last).where(User.state=="ACTIVE",User.verified_at.is_not(None),
                                                              User.decided_at.is_not(None))
                term=q.strip().lstrip("#")
                if term:
                    number=int(term) if term.isascii() and term.isdigit() and len(term)<19 else -1
                    stmt=stmt.where(or_(User.id==number,(User.first+" "+User.last).icontains(term,autoescape=True)))
                ctx["matches"]=db.execute(stmt.order_by(User.first,User.id).limit(50)).all()
            return page(request,"teampay",**ctx)

    async def parse(request:Request):
        return await payload(request,Cash)

    @api.post("/sandbox/cash")
    def save(request:Request,data=Depends(parse)):
        try:
            if data.kind=="loan":
                if not hasattr(request.app.state,"loan_engine"):
                    raise Denied()
                with loan_lab.session(request) as (db,user):
                    if not upi.slot_for(db,user.id):
                        raise Denied()
                    receipt=record(request,db,user,db.get(User,data.member),data)
            else:
                with db_for(request) as db:
                    ledger.lock(db)
                    user=actor(request,db)
                    authorize(db,user)
                    receipt=record(request,db,user,db.get(User,data.member),data)
        except IntegrityError:
            raise Denied(409,"Cash voucher already used or conflicting. Check receipts.") from None
        return {"next":f"/cash?receipt={receipt}"+("&simulation=true" if data.kind=="loan" else "")}
