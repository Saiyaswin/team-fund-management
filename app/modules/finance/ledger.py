"""Debit positive. Every financial command holds the same local fund lock."""
from datetime import date
from sqlalchemy import select, func
from app.modules.identity.models import User, AdminSlot
from app.modules.identity.security import Denied, now
from app.modules.contributions.service import IST, money
from .models import Journal, Line, Notice, Entry, Review

ASSETS = ("cash","bank","clearing","principal","interest_due")
ACCOUNTS = ASSETS + ("contributions","advances","interest","expenses","fees","accrued","unallocated","donations","other_income","opening")


def require(condition, message="Invalid or already processed transaction."):
    if not condition:
        raise Denied(409,message)


def today():
    return now().astimezone(IST).date()


def lock(db, *, shared=False):
    # Take a current locking read before the first consistent read on MySQL.
    primary = select(AdminSlot.user_id).where(AdminSlot.slot == 1).scalar_subquery()
    require(db.scalar(select(User.id).where(User.id == primary).with_for_update(read=shared)),
            "Primary administrator required.")


def balances(db):
    values = dict.fromkeys(ACCOUNTS,0)
    for name, amount in db.execute(select(Line.account,func.sum(Line.delta)).group_by(Line.account)):
        values[name] = int(amount)
    require(sum(values.values()) == 0, "Please reconcile Fund Transactions.")
    values["available"] = values["bank"] + values["cash"] + values["advances"]
    return values


def notify(db, recipient, key, message):
    db.add(Notice(recipient=recipient,event_key=key,message=message,created_at=now()))


def post(db, user, kind, key, evidence, day, lines, details, **links):
    require(day <= today() and len(lines)>=2 and sum(lines.values())==0)
    if evidence.startswith("BANK:"):
        from .upi_models import Submission
        owner=db.scalar(select(Submission.order_id).where(Submission.utr==evidence[5:]))
        require(owner is None or owner==links.get("order_id"),"Reference reserved by a UPI submission.")
    amounts = balances(db)
    require(amounts["advances"]+lines.get("advances",0)<=0)
    require(amounts["available"]+sum(lines.get(k,0) for k in ("cash","bank","advances"))>=0,
            "Funds reserved for advance contributions are unavailable.")
    total = sum(v for v in lines.values() if v>0)
    require(0 < total <= 2**63-1)
    for name, delta in lines.items():
        require(name in ACCOUNTS and type(delta) is int and delta != 0)
        if name in ASSETS:
            require(amounts[name]+delta>=0,"Insufficient funds or outstanding balance.")
    require(not db.scalar(select(Journal.id).where((Journal.evidence==evidence)|(Journal.event_key==key))),
            "Reference already posted.")
    entry=Journal(kind=kind,event_key=key,evidence=evidence,actor=user.id,amount=details.get("received",total),
                  business_date=day,posted_at=now(),details=details,**links)
    db.add(entry)
    db.flush()
    db.add_all(Line(journal=entry.id,account=k,delta=v) for k,v in lines.items())
    if entry.member and not kind.startswith("history "):
        label="Cash payment approved" if details.get("claim") else "Cash payment received" if details.get("cash_ref") else f"Sandbox {kind}"
        notify(db,entry.member,key,f"{label} · TF-{entry.id} · {money(entry.amount)}")
    db.flush()
    return entry


def find(db, cls, key):
    obj=db.get(cls,key)
    if not obj:
        raise Denied(404,"Record unavailable.")
    return obj


def bank_line(db, journal):
    return db.scalar(select(Line).where(Line.journal==journal,Line.account=="bank"))


def match(db, entry, journal):
    require(entry.booked_on>=journal.business_date)
    line=bank_line(db,journal.id)
    require(line and not entry.matched and entry.delta==line.delta and
            entry.ref==journal.evidence.removeprefix("BANK:") and journal.evidence.startswith("BANK:"))
    entry.matched=line.id


def manage(db,user,action,c):
    if action=="statement":
        require(c.day<=today() and c.destination=="TEAMFUND-SANDBOX-INR")
        db.add(Entry(ref=c.ref,delta=c.amount if c.side=="credit" else -c.amount,
                     booked_on=c.day,actor=user.id))
    elif action in ("investigate","match"):
        entry=find(db,Entry,c.target)
        require(not entry.matched)
        if action=="match":
            match(db,entry,find(db,Journal,c.link))
        else:
            require(c.note)
            entry.notes=c.note
    elif action=="settle":
        receipt=find(db,Journal,c.target)
        require(receipt.kind=="collection" and receipt.details["asset"]=="clearing"
                and c.fee<receipt.amount and c.day>=receipt.business_date)
        lines={"clearing":-receipt.amount,"bank":receipt.amount-c.fee}
        if c.fee:
            lines["fees"]=c.fee
        post(db,user,action,f"settle:{receipt.id}","BANK:"+c.ref,c.day,lines,
             {"fee":c.fee},parent=receipt.id)
    elif action=="expense":
        details=dict(title=c.title,description=c.note,category=c.category,asset=c.asset,
                     receipt=c.attachment)
        post(db,user,action,"expense:"+c.ref,c.asset.upper()+":"+c.ref,c.day,
             {c.asset:-c.amount,"expenses":c.amount},details)
    elif action in ("correct","reverse"):
        item=find(db,Journal,c.target)
        require(item.kind=="expense" and not db.scalar(select(Journal.id).where(Journal.parent==item.id)))
        if action=="correct":
            db.add(Review(journal=item.id,actor=user.id,reason=c.note,created_at=now()))
        else:
            asset=item.details["asset"]
            post(db,user,"expense reversal",f"reverse:{item.id}",asset.upper()+":"+c.ref,today(),
                 {asset:item.amount,"expenses":-item.amount},{"reason":c.note},parent=item.id)
    else:
        raise Denied()
