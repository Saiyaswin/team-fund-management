"""Direct UPI evidence. Only independent bank reconciliation can post a receipt."""
from datetime import date
from typing import Literal
from hashlib import sha256
import json
import secrets
import struct
from urllib.parse import urlencode,quote
import zlib

from pydantic import Field, field_validator
from sqlalchemy import select
from app.modules.audit.models import AuditEvent
from app.modules.contributions.models import Cycle, Obligation
from app.modules.contributions.service import IST
from app.modules.identity.inputs import Input
from app.modules.identity.models import User
from app.modules.identity.security import Denied, now
from app.modules.identity.service import slot_for as identity_slot
from app.modules.operations.archive import seal
from .inputs import Item, Amount, Repay
from .ledger import require, today, notify, find
from .models import Order, Journal, Entry
from .upi_models import Receiver, Submission
from . import teampay, advances, loans

STATUS={"PENDING":"Pending Verification","APPROVED":"Approved","REJECTED":"Rejected"}
MAX_BYTES=4_800_000
# Release gate. No environment toggle, user role or configuration request enables live funds.
APPROVED_RECEIVER=None


def slot_for(db,uid):
    if db.info.get("loan_lab"):
        return db.info["roles"].get(uid)
    return identity_slot(db,uid)


class Address(Input):
    vpa:str=Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}@[a-zA-Z][a-zA-Z0-9.-]{1,31}$")

    @field_validator("vpa")
    @classmethod
    def normalize(cls,value):
        return value.lower()


class Configure(Address):
    name:str=Field(min_length=2,max_length=80)

    @field_validator("name")
    @classmethod
    def printable(cls,value):
        if not value.isprintable() or not any(c.isalpha() for c in value):
            raise ValueError
        return value.strip()


class Evidence(Input):
    utr:str=Field(pattern=r"^[0-9]{12}$")
    day:date
    amount:Amount


class Month(Input):
    month:date
    amount:Amount


class Claim(Evidence):
    portion:Amount | None=None
    mode:Literal["interest","custom","full"] | None=None
    receiver:Amount
    loan:Amount | None=None
    items:list[Item]=Field(default_factory=list,max_length=100)
    advance:date | None=None
    months:list[Month]=Field(default_factory=list,max_length=100)
    width:int=Field(ge=1,le=2000)
    height:int=Field(ge=1,le=2000)


class Approval(Input):
    verified_day:date | None=None
    target:Amount
    utr:str=Field(pattern=r"^[0-9]{12}$")
    checked:str=Field(pattern="^confirmed$")


class Rejection(Input):
    target:Amount
    reason:str=Field(min_length=1,max_length=240,pattern=r"\S")


def png(width,height,raw):
    """Accept only exact-size RGBA pixels, never retain uploaded file bytes or metadata."""
    require(1<=width<=2000 and 1<=height<=2000 and len(raw)==width*height*4<=MAX_BYTES,
            "Invalid screenshot dimensions.")
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    stride=width*4
    scan=b"".join(b"\0"+raw[i:i+stride] for i in range(0,len(raw),stride))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,6,0,0,0))+
            chunk(b"IDAT",zlib.compress(scan,3))+chunk(b"IEND",b""))


def audit(db,user,event,obj):
    changes={"status":getattr(obj,"status","configured")}
    at=getattr(obj,"reviewed_at",None) or now()
    if event in ("approved","rejected"):
        if db.info.get("loan_lab") and event=="approved":
            changes["verified_day"]=obj.paid_on.isoformat()
        changes.update(reviewer_name=f"Sandbox member #{user.id}" if db.info.get("loan_lab") else f"{user.first} {user.last}",reviewer_id=user.id,
                       reviewed_at=at.isoformat(),bank_credit_confirmed=event=="approved")
    db.add(AuditEvent(actor=user.id,action="upi."+event,entity=obj.__tablename__,entity_id=obj.id,
                      request_key=secrets.token_hex(16),changes=changes,occurred_at=at))


def latest(db):
    if db.info.get("loan_lab"):
        key=db.info.get("receiver_id")
        return db.get(Receiver,key) if key else None
    return db.scalar(select(Receiver).order_by(Receiver.id.desc()).limit(1))


def details(db,receiver):
    return json.loads(seal(db,receiver.details,True))


def configure(db,user,data):
    slot=slot_for(db,user.id)
    if not slot or not slot.is_primary:
        raise Denied()
    row=Receiver(details=seal(db,data.model_dump_json().encode()),configured_by=user.id,created_at=now())
    db.add(row)
    db.flush()
    audit(db,user,"configure",row)


def receiver_pin(receiver):
    return sha256(str(receiver.id).encode()+b":"+receiver.details).hexdigest()


def receiver_view(db):
    receiver=latest(db)
    if receiver is None:
        return None
    info=details(db,receiver)
    live=APPROVED_RECEIVER==receiver_pin(receiver)
    # A scannable payment URI would itself enable transfers.
    uri=("upi://pay?"+urlencode(dict(pa=info["vpa"],pn=info["name"],cu="INR"),quote_via=quote)
         if live else None)
    return dict(id=receiver.id,live=live,uri=uri,**info)


def pending_loan(db,member,loan):
    groups=db.scalars(select(Order.items).join(Submission,Submission.order_id==Order.id)
                      .where(Submission.member==member,Submission.status=="PENDING"))
    return any(items[0].get("loan")==loan for items in groups)


def check_loan(db,member,loan,day,amount,mode):
    if not loans.policy(db):
        raise Denied(403,"Lending is inactive.")
    origin=db.scalar(select(Journal).where(Journal.loan==loan,Journal.kind=="disburse",
                                           Journal.member==member))
    require(origin and origin.business_date<=day,
            "Check the disbursement date and outstanding balance.")
    principal,interest=loans.outstanding(db,member,loan,day)
    poll=db.get(loans.Request,loan)
    quote=loans.early_quote(db,poll,origin.business_date,day)
    return loans.split_payment(poll,principal,interest,amount,mode,quote)


def submit(db,user,data,raw):
    require(data.loan or data.mode is None)
    require(data.mode=="custom" or data.portion is None)
    if db.info.get("loan_lab") and not data.loan:
        raise Denied()
    current=latest(db)
    require(current and current.id==data.receiver,"Receiver changed. Reload before submitting.")
    require(data.day<=today() and sum(map(bool,(data.items,data.advance,data.loan,data.months)))==1,
            "Check the date and total against the selected months.")
    require(not db.scalar(select(Submission.id).where(Submission.utr==data.utr)) and
            not db.scalar(select(Journal.id).where(Journal.evidence=="BANK:"+data.utr)),
            "Transaction reference unavailable.")
    if data.loan:
        require(data.day==today(),"Loan proof must use today's IST date. Other dates are estimates only.")
        principal,interest=check_loan(db,user.id,data.loan,data.day,data.amount,data.mode)
        if data.mode=="custom" and db.get(loans.Request,data.loan).terms.get("minimum_days"):
            require(data.portion==principal,"The selected principal and payment total do not match.")
        require(receiver_view(db)["live"] and not pending_loan(db,user.id,data.loan),
                "Receiver inactive or payment awaiting review.")
        items=[dict(loan=data.loan,amount=data.amount)]
        if data.mode:
            items[0].update(mode=data.mode,principal=principal,interest=interest)
    elif data.advance or data.months:
        offers={o["month"]:o["amount"] for o in advances.options(db,user)}
        selected=data.months or [Month(month=data.advance,amount=data.amount)]
        require(receiver_view(db)["live"] and len({m.month for m in selected})==len(selected)
                and sum(m.amount for m in selected)==data.amount
                and all(m.amount<=offers.get(m.month,0) for m in selected),
                "Check eligible months, rates and pending payments. Reload TeamPay.")
        items=[m.model_dump(mode="json") for m in selected]
    else:
        require(sum(x.amount for x in data.items)==data.amount)
        items=[i.model_dump() for i in data.items]
        teampay.check_items(db,user.id,items)
        ids={i.id for i in data.items}
        pending=db.scalars(select(Order.items).join(Submission,Submission.order_id==Order.id)
                           .where(Submission.member==user.id,Submission.status=="PENDING"))
        require(not any(ids.intersection(i.get("id") for i in group) for group in pending),
                "A selected month is already awaiting review.")
        reserved=advances.pending_months(db,user.id)
        if reserved:
            require(not any(r["id"] in ids and r["month"] in reserved for r in teampay.history(db,user.id)),
                    "Advance pending review.")
    proof=seal(db,png(data.width,data.height,raw))
    order=Order(member=user.id,entered_by=user.id,key="direct:"+secrets.token_hex(16),
                method="DIRECT_UPI",amount=data.amount,items=items,created_at=now())
    db.add(order)
    db.flush()
    row=Submission(order_id=order.id,receiver_id=current.id,member=user.id,utr=data.utr,
                   paid_on=data.day,screenshot=proof,status="PENDING",submitted_at=now())
    db.add(row)
    db.flush()
    audit(db,user,"submit",row)


def review(db,user,data):
    if not slot_for(db,user.id):
        raise Denied()
    row=db.scalar(select(Submission).where(Submission.id==data.target).with_for_update())
    require(row and row.status=="PENDING","This submission is no longer pending.")
    if db.info.get("loan_lab"):
        require(row.member!=user.id,"Another administrator must review this repayment.")
    if isinstance(data,Rejection):
        row.reason=data.reason.strip()
        row.status="REJECTED"
        notify(db,row.member,f"upi-rejected:{row.id}",f"UPI submission #{row.id} rejected. See TeamPay.")
    else:
        require(isinstance(data,Approval) and data.checked=="confirmed" and data.utr==row.utr,
                "The verified bank UTR must match the submitted reference.")
        order=find(db,Order,row.order_id)
        require(order.method=="DIRECT_UPI" and order.member==row.member and
                sum(i["amount"] for i in order.items)==order.amount)
        advance="month" in order.items[0]
        loan=order.items[0].get("loan")
        if loan:
            require(row.member!=user.id,"Another administrator must verify this repayment.")
            verified=data.verified_day if db.info.get("loan_lab") else row.paid_on
            require(verified==row.paid_on and verified<=today(),
                    "The independently verified bank date must match the submitted date.")
            item=order.items[0]
            mode=item.get("mode")
            split=check_loan(db,row.member,loan,verified,order.amount,mode)
            require(not mode or split==(item["principal"],item["interest"]),"Repayment quote changed.")
        elif not advance:
            teampay.check_items(db,row.member,order.items)
        credit=db.scalar(select(Entry).where(Entry.ref==row.utr).with_for_update())
        if credit is None:
            credit=Entry(ref=row.utr,booked_on=row.paid_on,delta=order.amount,actor=user.id,
                         notes=f"UPI submission #{row.id} manually confirmed by administrator. No bank feed.")
            db.add(credit)
            db.flush()
        require(not credit.matched and credit.booked_on==row.paid_on and credit.delta==order.amount,
                "Bank credit already matched or inconsistent.")
        if loan:
            poll=find(db,loans.Request,loan)
            require(poll.borrower==row.member and poll.decision=="approve")
            payment=Repay(target=loan,asset="bank",ref=row.utr,day=verified,amount=order.amount,
                          checked="confirmed")
            loans.record_repayment(db,user,poll,payment,credit,order.id,mode)
        elif advance:
            advances.approve(db,user,order,row,credit)
        else:
            teampay.post_collection(db,user,order,"bank",row.utr,row.paid_on,
                                    dict(method="UPI",asset="bank",mode="manual bank review",
                                         entered_by=row.member,receiver_id=row.receiver_id),credit)
        row.status="APPROVED"
    row.reviewer=user.id
    row.reviewed_at=now()
    audit(db,user,row.status.lower(),row)


def context(db,user):
    reviewer=bool(slot_for(db,user.id))
    stmt=(select(Submission,Order,Journal.id).join(Order,Order.id==Submission.order_id)
          .outerjoin(Journal,Journal.order_id==Order.id).order_by(Submission.id.desc()))
    if not reviewer:
        stmt=stmt.where(Submission.member==user.id)
    submissions=[]
    for item,order,receipt in db.execute(stmt):
        submissions.append((item,order,receipt,details(db,db.get(Receiver,item.receiver_id))))
    ids={part["id"] for _,order,_,_ in submissions for part in order.items if "id" in part}
    months=dict(db.execute(select(Obligation.id,Cycle.month).join(Cycle)
                           .where(Obligation.id.in_(ids))).all()) if ids else {}
    names={}
    if reviewer:
        users={uid for row,_,_,_ in submissions for uid in (row.member,row.reviewer) if uid}
        names={uid:f"{first} {last}" for uid,first,last in db.execute(
            select(User.id,User.first,User.last).where(User.id.in_(users)))}
        if db.info.get("loan_lab"):
            names={uid:"Test member" for uid in users}
    for _,order,_,_ in submissions:
        for part in order.items:
            if "month" in part:
                months[part["month"]]=date.fromisoformat(part["month"])
    receiver=receiver_view(db)
    forecast,credits=advances.forecast(db,user)
    offers=[r for r in forecast if r["amount"] and not r["pending"]] if receiver and receiver["live"] else []
    reserved=advances.pending_months(db,user.id)
    return dict(receiver=receiver,reviewer=reviewer,submissions=submissions,statuses=STATUS,
                offers=offers,reserved=reserved,upi_names=names,upi_months=months,upi_zone=IST,
                reconciliation=[r for r in forecast if r["paid"] or r["credit"]],advance_credits=credits)
