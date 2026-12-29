"""Primary-reviewed originals. All amounts are paise and all days are IST dates."""
from collections import defaultdict
from datetime import date
import json
import re

from sqlalchemy import select, func, text

from app.modules.audit.models import AuditEvent
from app.modules.contributions import service as fund
from app.modules.finance import ledger
from app.modules.finance.models import Journal
from app.modules.identity import service as auth
from app.modules.identity.models import User
from app.modules.identity.security import Denied, now
from . import archive
from .models import HistoricalRecord, HistoricalPeriod, Batch

START = date(2025, 9, 1)
LIVE = date(2027, 1, 1)
LOAN_PAYMENT = ("total_paid","paid_day","paid_method","paid_reference","principal","interest")
COMMON = "source day member"
PAY = "amount method reference"
FIELDS = {
    "membership": COMMON+" start last end status rate replaces reason",
    "contribution": COMMON+" "+PAY+" months rate monthly_total",
    "loan": COMMON+" "+PAY+" interest_rate calculation agreed_interest maturity intermediary status",
    "repayment": COMMON+" "+PAY+" original principal interest",
    "expense": COMMON+" "+PAY+" category description responsible",
    "donation": COMMON+" "+PAY+" donor purpose",
    "income": "source day "+PAY+" category description",
    "opening": "source day amount method reason",
    "allocate": "source day original method reference reason",
    "reverse": "source day original reason",
}
FIELDS = {k:v.split()+["remarks","evidence"] for k,v in FIELDS.items()}
FIELDS["loan"].extend(LOAN_PAYMENT)
METHODS = {"CASH":"cash","UPI":"bank","BANK_TRANSFER":"bank","UNKNOWN":"unallocated"}


def primary(db, user):
    slot = auth.slot_for(db,user.id)
    if not slot or not slot.is_primary:
        raise Denied()


def check(ok, message):
    if not ok:
        raise Denied(422,message)


def day(value):
    check(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value),"Use an unambiguous YYYY-MM-DD date.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Denied(422,"Invalid calendar date.") from None


def integer(value, zero=False):
    check(re.fullmatch(r"[0-9]{1,14}",value) and (zero or int(value)>0),"Enter a valid amount in rupees or select a member.")
    return int(value)


def eligible(period, month):
    return (period["status"]=="eligible" and period["start"]<=month
            and (not period.get("last") or month<=period["last"]))


def active(rows):
    removed={r["original"] for r in rows if r["kind"]=="reverse"}
    removed.update(r["replaces"] for r in rows if r.get("replaces"))
    return [r for r in rows if r["source"] not in removed and r["kind"] not in ("reverse","period_change")]


def periods(rows, uid):
    return [r for r in rows if r["kind"]=="membership" and r["member"]==uid]


def split(row):
    return dict(zip(row["months"].split(","),row["parts"]))


def outstanding(rows, loan):
    return loan["amount"]-sum(r["principal"] for r in rows if r["kind"]=="repayment" and r["original"]==loan["source"])


def prepare(raw, prior, people, current):
    kind=raw.get("kind")
    check(kind in FIELDS and set(raw)<=set(FIELDS[kind]+["kind","attachment"]),"Unknown fields.")
    r={k:raw.get(k,"").strip() for k in FIELDS[kind]}
    if raw.get("attachment"):
        r["attachment"]=raw["attachment"]
    check(all(len(v)<=180 and (not v or v.isprintable()) for k,v in r.items() if k!="evidence"),"Use short plain text.")
    check(len(r["evidence"].encode())<=3500 and all(c.isprintable() or c in "\r\n\t" for c in r["evidence"]),
          "Use plain text evidence up to 3500 bytes.")
    r.update(kind=kind,source=r["source"].upper(),lines={},member=integer(r["member"]) if r.get("member") else None)
    check(not r["source"].startswith("EDIT-") and re.fullmatch("[A-Z0-9-]{1,64}",r["source"]),"We could not identify this entry. Create a fresh preview.")
    check(not any(x["source"]==r["source"] for x in prior),"This entry already exists. Check the activity list.")
    rows=active(prior)
    when=day(r["day"])
    check(START<=when<=ledger.today(),"Date outside history.")
    uid=r["member"]
    if uid or kind in ("membership","contribution","loan","repayment"):
        check(uid in people,"Map an approved, verified member with a successful login.")
    if kind=="membership":
        if r["replaces"]:
            old=next((p for p in periods(rows,uid) if p["source"]==r["replaces"].upper()),None)
            check(old and r["reason"],"Identify the original membership period and explain the change.")
            r["replaces"]=old["source"]
            rows.remove(old)
        check(r["status"] in ("eligible","ineligible"),"Confirm contribution eligibility.")
        end=day(r["end"]) if r["end"] else date.max
        check(when<=end and (not r["end"] or end<=ledger.today()),"Check leaving date.")
        check(all(end<day(p["day"]) or (p["end"] and day(p["end"])<when) for p in periods(rows,uid)),
              "Overlapping period. Preview a reversal first.")
        if r["status"]=="eligible":
            r["rate"]=integer(r["rate"])
            check(when.replace(day=1)<=day(r["start"]+"-01")<=end,"Check contribution start.")
            check(not r["end"] or r["last"],"Specify the last eligible month for a closed period.")
            if r["last"]:
                check(day(r["start"]+"-01")<=day(r["last"]+"-01")<=end,"Check last eligible month.")
            for p in periods(rows,uid):
                if p["status"]=="eligible":
                    check((r["last"] and r["last"]<p["start"]) or (p["last"] and p["last"]<r["start"]),
                          "A month cannot be eligible in two periods.")
        return r
    if kind=="reverse" or kind=="allocate" or kind=="repayment":
        r["original"]=r["original"].upper()
        linked=next((x for x in rows if x["source"]==r["original"]),None)
        check(linked and linked["day"]<=r["day"],"Choose an existing record and a date on or after its original date.")
        if kind!="repayment":
            check(r["reason"],"Explain this correction.")
            r["member"]=linked["member"]
            check(not any(x.get("original")==r["original"] for x in rows),"Reverse dependent records first.")
            if kind=="reverse":
                if linked["kind"]=="membership":
                    r["cancel_period"]=linked["source"]
                    check(not any(x["member"]==linked["member"] and x["kind"] in ("loan","contribution")
                                  for x in rows),"Reconcile dependent financial records first.")
                r.update(lines={k:-v for k,v in linked["lines"].items()},amount=linked.get("amount",0))
                return r
            check(linked["kind"]!="allocate" and linked["lines"].get("unallocated"),"Only unallocated records can be assigned.")
    method=r["method"]
    check(method in METHODS and (method!="UNKNOWN" or kind in ("contribution","expense","loan","repayment")),
          "Confirm the original payment method.")
    asset=METHODS[method]
    if kind=="allocate":
        delta=linked["lines"]["unallocated"]
        r.update(amount=abs(delta),lines={"unallocated":-delta,asset:delta})
        return r
    amount=r["amount"]=integer(r["amount"])
    if kind=="opening":
        check(r["reason"] and when==START and asset in ("cash","bank") and not any(
            x["kind"]=="opening" and asset in x["lines"] for x in rows),
            "Only a documented pre-September balance per asset can be brought forward on September 1.")
    if kind in ("loan","contribution"):
        check(any(p["day"]<=r["day"]<=(p["end"] or "9999-12-31") for p in periods(rows,uid)),
              "Payment or disbursement outside membership.")
    if kind=="contribution":
        months=[m.strip() for m in r["months"].split(",")]
        rate=r["rate"]=integer(r["rate"])
        check(len(set(months))==len(months) and len(months)<=16,"Check allocation months.")
        r.update(months=",".join(months),parts=[])
        left=amount
        for m in months:
            check(START<=day(m+"-01")<LIVE and (uid,m) not in current and
                  any(eligible(p,m) for p in periods(rows,uid)),"Month outside eligible history or already issued.")
            previous=[x for x in rows if x["kind"]==kind and x["member"]==uid and m in split(x)]
            check(all(x["rate"]==rate for x in previous),"Conflicting monthly rate.")
            part=min(left,rate-sum(split(x)[m] for x in previous))
            check(part>0,"Already paid or empty allocation.")
            r["parts"].append(part)
            left-=part
        check(left==0,"Payment exceeds selected months.")
    if kind=="loan":
        check(re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,6})?",r["interest_rate"]),
              "Enter the original interest rate.")
        if r["agreed_interest"]:
            r["agreed_interest"]=integer(r["agreed_interest"],True)
        elif not r["interest_rate"].strip("0."):
            # A zero rate is independent of the period. Other rates require verified terms.
            r["agreed_interest"]=0
        check(not r["maturity"] or day(r["maturity"])>=when,"Check maturity.")
        # Keep the declaration in the encrypted draft. Only receipts carry actual payments.
        for key in LOAN_PAYMENT:
            r.pop(key)
    if kind=="repayment":
        check(linked["kind"]=="loan" and uid==linked["member"],"Wrong loan or borrower.")
        check(r["principal"] and r["interest"],"Needs reconciliation. Verify both allocations before posting. Enter zero only when documented.")
        p=r["principal"]=integer(r["principal"],True)
        i=r["interest"]=integer(r["interest"],True)
        check(p+i==amount and p<=outstanding(rows,linked),"Check principal and interest against outstanding principal.")
        if linked.get("agreed_interest") not in (None,""):
            check(sum(x["interest"] for x in rows if x["kind"]=="repayment" and x["original"]==linked["source"])+i<=linked["agreed_interest"],
                  "Interest exceeds the documented agreement.")
        r["lines"]={k:v for k,v in ((asset,amount),("principal",-p),("interest",-i)) if v}
        return r
    if kind in ("expense","income"):
        check(r["category"] and r["description"] and (kind=="income" or r["responsible"]),"Complete category, description and responsible person.")
    if kind=="donation":
        check((uid or r["donor"]) and not (uid and r["donor"].casefold()=="anonymous") and r["purpose"],"Enter a donor or Anonymous and purpose.")
    account=dict(expense="expenses",loan="principal",contribution="contributions",donation="donations",
                 income="other_income",opening="opening")[kind]
    delta=-amount if kind in ("expense","loan") else amount
    r["lines"]={asset:delta,account:-delta}
    return r



def params(db,user):
    uid,sid=db.info.get("history_session",(None,None))
    if uid!=user.id or not sid:
        raise Denied()
    return dict(uid=uid,sid=sid)


def candidates(db,user):
    primary(db,user)
    if db.get_bind().dialect.name=="mysql":
        logins=dict(db.execute(text("CALL history_people(:uid,:sid)"),params(db,user)).all())
    else:
        logins=dict(db.execute(select(User.id,func.min(AuditEvent.occurred_at))
            .join(AuditEvent,AuditEvent.entity_id==User.id)
            .where(AuditEvent.entity=="users",AuditEvent.action=="login",AuditEvent.actor==User.id,
                   AuditEvent.occurred_at>=User.verified_at,AuditEvent.occurred_at>=User.decided_at)
            .group_by(User.id)).all())
    return {u.id:dict(name=u.first+" "+u.last,registered=u.created_at,verified=u.verified_at,approved=u.decided_at,
                      login=logins[u.id]) for u in db.scalars(select(User).where(
        User.id.in_(logins),User.state==auth.ACTIVE,User.verified_at.is_not(None),
        User.decided_by.is_not(None),User.decided_at.is_not(None)))}


def records(db,user,full=False,*,statement=False,subject=None):
    if subject is not None and subject!=user.id:
        full=True
    if full:
        primary(db,user)
    h=HistoricalRecord
    if db.get_bind().dialect.name=="mysql":
        data=db.execute(text("CALL history_read(:uid,:sid,:full)"),dict(params(db,user),full=int(full))).all()
    else:
        stmt=select(h.encrypted,h.journal,h.created_at,h.actor).order_by(h.id)
        data=db.execute(stmt if full else stmt.where(h.member==user.id)).all()
    result=[]
    for blob,jid,at,actor in data:
        r=json.loads(archive.seal(db,blob,True))
        r.update(journal=jid,entered=at.isoformat(),actor=actor)
        result.append(r)
    if full and not statement:
        return result
    keys={"kind","member","day","start","last","end","status","rate","amount","months","parts","source",
          "original","principal","interest","agreed_interest","maturity","calculation","interest_rate","journal"}
    if statement:
        return [{k:v for k,v in r.items() if k in keys | {"reference","method","replaces"}}
                for r in result if r["member"]==(subject or user.id) and
                r["kind"] in ("membership","contribution","loan","repayment","reverse","period_change")]
    return [{k:v for k,v in r.items() if k in keys} for r in active(result)
            if r["kind"] in ("membership","contribution","loan","repayment")]


def encode(data):
    return json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()


def evidence(r):
    ref=r.get("reference","").upper()
    if ref:
        check(re.fullmatch(r"[A-Z0-9./_-]{1,100}",ref),"Check the transaction reference.")
        return ("BANK" if r["method"] in ("UPI","BANK_TRANSFER") else r["method"])+":"+ref
    return "HISTORY:"+r["source"]


def fingerprint(r):
    return archive.digest(encode({k:v for k,v in r.items() if k in (
        "kind","member","day","amount","method","months","original","donor","purpose","category","description")}))


def loan_payment(item,raw):
    """Return at most one new receipt. Linked dated rows already represent the cash."""
    from . import history_display as ui
    # New loans have no embedded receipt. Keep legacy import reconciliation intact.
    if not item.get("total_paid"):
        check(not any(item.get(k) for k in LOAN_PAYMENT[1:]),
              "Needs reconciliation. Record this receipt in Repayments.")
        return None
    paid=integer(item["total_paid"],True)
    linked=[x for x in raw if x.get("kind")=="repayment" and
            x.get("original","").upper()==item["source"]]
    details=any(item.get(k) for k in LOAN_PAYMENT[1:])
    if linked:
        check(not details and paid==sum(integer(x.get("amount","")) for x in linked),
              "Needs reconciliation. Total Paid must equal the separate repayments. Do not enter them twice.")
        return None
    if not paid:
        check(not details,"Needs reconciliation. Remove payment details or correct Total Paid.")
        return None
    check(item.get("paid_day") and item.get("paid_method"),
          "Needs reconciliation. Supply the actual repayment date and method.")
    p,i=item.get("principal",""),item.get("interest","")
    if not p and not i:
        check(item.get("agreed_interest"),"Needs reconciliation. Verify the principal or interest received.")
        agreed=integer(item["agreed_interest"],True)
        check(not agreed or paid==integer(item["amount"])+agreed,
              "Needs reconciliation. Verify the principal or interest received for this partial payment.")
        i=str(agreed)
    if not p:
        p=str(paid-integer(i,True))
    if not i:
        i=str(paid-integer(p,True))
    check(p.isdigit() and i.isdigit() and integer(p,True)+integer(i,True)==paid,
          "Needs reconciliation. Principal and interest must add up to Total Paid.")
    return ui.normalize([dict(kind="repayment",original=item["source"],member=item["member"],
        amount=str(paid),principal=p,interest=i,day=item["paid_day"],method=item["paid_method"],
        reference=item.get("paid_reference",""))],inr=False)[0]


def validate(db,user,raw):
    people=candidates(db,user)
    prior=records(db,user,True)
    current={(r["member"],r["month"].isoformat()[:7]) for r in fund.history(db,None)}
    state=[len(prior),db.scalar(select(func.max(Journal.id))),sorted(current)]
    refs=set(db.scalars(select(Journal.evidence)))
    balance=ledger.balances(db)
    errors=[]
    planned=[]
    from . import history_display as ui
    queue=list(enumerate(raw,1))
    for position,(index,item) in enumerate(queue):
        try:
            for key in ui.AMOUNTS.intersection(item):
                check(not item[key].startswith("invalid:"),ui.LABELS[key]+": use rupees with at most two decimal places.")
            if item.get("attachment"):
                from .history_evidence import read
                read(db,user.id,item["attachment"])
            r=prepare(item,prior+planned,people,current)
            if r["kind"]=="loan":
                receipt=loan_payment(item,raw)
                if receipt:
                    queue.insert(position+1,(index,receipt))
            if r["kind"]=="membership":
                check(all(m<r["day"][:7] or eligible(r,m) or (r["end"] and m>r["end"][:7])
                          for uid,m in current if uid==r["member"]),"Reconcile issued obligations first.")
            if r["lines"]:
                ref=evidence(r)
                check(ref not in refs,"Duplicate transaction reference.")
                check(not any(fingerprint(x)==fingerprint(r) and (not r.get("reference") or
                      not x.get("reference") or evidence(x)==ref) for x in active(prior+planned)),
                      "Possible duplicate transaction. Review references.")
                updated=balance.copy()
                for account,delta in r["lines"].items():
                    updated[account]+=delta
                check(all(updated[k]>=0 for k in ledger.ASSETS) and
                      updated["cash"]+updated["bank"]+updated["advances"]>=0,
                      "Insufficient allocated balance or reserved advance funds.")
                balance=updated
                refs.add(ref)
            planned.append(r)
        except Denied as exc:
            errors.append(f"Row {index}: {exc.message}")
    updated=active(prior+planned)
    for uid in {x["member"] for x in planned if x.get("replaces") or x.get("cancel_period")}:
        ps=periods(updated,uid)
        for x in updated:
            if x["member"]!=uid or x["kind"] not in ("contribution","loan"):
                continue
            if not any(p["day"]<=x["day"]<=(p["end"] or "9999-12-31") for p in ps) or (
                x["kind"]=="contribution" and any(not any(eligible(p,m) for p in ps) for m in split(x))):
                errors.append(f"Review the {x['kind']} dated {ui.indian(x['day'])} before changing this period.")
        if any(not any(eligible(p,m) for p in ps) for member,m in current if member==uid):
            errors.append(f"Reconcile existing obligations for member #{uid}.")
    for m in {x["months"] for x in planned if x.get("monthly_total")}:
        payments=[x for x in planned if x["kind"]=="contribution" and m in split(x)]
        declared={x["monthly_total"] for x in payments if x["monthly_total"]}
        if declared!={str(sum(split(x)[m] for x in payments))}:
            errors.append(f"Check {m} workbook total against the payments entered.")
    return dict(rows=planned,errors=errors,state=archive.digest(encode(state)))


def save_membership(db,user,uid,joined,status,previous):
    """Called under the posting lock. Only the server derives contribution terms."""
    from . import history_display as ui
    primary(db,user)
    check(START<=day(joined)<=ledger.today(),"Joining date must be within recorded history.")
    latest=max(periods(active(records(db,user,True)),uid),key=lambda p:p["day"],default=None)
    check(previous==(latest["source"] if latest else ""),
          "Membership changed. Refresh the member before saving.")
    # A later joining date starts a separate period after a recorded departure.
    old=latest if latest and (not latest["end"] or joined<=latest["end"]) else None
    end=((old and old["end"]) or ledger.today().isoformat()) if status=="inactive" else ""
    check(not old or (old["day"],old["end"])!=(joined,end),"This membership is already saved.")
    start=joined[:7]
    last=end[:7]
    if old:
        if old["start"]>old["day"][:7]:
            start=max(start,old["start"])
        if old["last"] and old["last"]!=old["end"][:7]:
            last=old["last"]
        check(not last or start<=last,"Joining date conflicts with the recorded contribution period.")
    row=dict(kind="membership",member=str(uid),day=joined,end=end,
             status=old["status"] if old else "eligible")
    if row["status"]=="eligible":
        row.update(start=start,last=last,rate=str(old["rate"] if old else fund.DEFAULT))
    if old:
        row.update(replaces=old["source"],reason="Administrator updated joining date or membership status.",
                   remarks=old.get("remarks",""),evidence=old.get("evidence",""))
    bid=stage(db,user,ui.normalize([row],inr=False))
    batch,data=review(db,user,bid)
    errors=data["preview"]["errors"]
    if errors:
        raise Denied(422,errors[0])
    confirm(db,user,bid,batch.digest)
    return bid


def stage(db,user,raw):
    primary(db,user)
    check(0<len(raw)<=300,"Supply 1–300 rows.")
    review=validate(db,user,raw)
    data=encode(dict(history=raw,preview=review))
    checksum=archive.digest(data)
    old=db.scalar(select(Batch).where(Batch.digest==checksum))
    if old:
        check(old.submitted_by==user.id and not old.confirmed_at,"Duplicate draft.")
        return old.id
    blob=archive.seal(db,data)
    check(len(blob)<60000,"Split this workbook into smaller batches.")
    batch=Batch(digest=checksum,submitted_by=user.id,created_at=now(),encrypted=blob,row_count=len(raw))
    db.add(batch)
    db.flush()
    auth.audit(db,"history.preview",user,user.id)
    return batch.id


def review(db,user,bid):
    primary(db,user)
    b=db.scalar(select(Batch).where(Batch.id==bid).with_for_update())
    check(b and b.submitted_by==user.id and not b.confirmed_at,"Unknown or finalized draft.")
    data=archive.read(db,b)
    check(isinstance(data,dict) and archive.digest(encode(data))==b.digest,"Invalid draft.")
    return b,data


def confirm(db,user,bid,checksum):
    primary(db,user)
    b,data=review(db,user,bid)
    check(b.digest==checksum and not data["preview"]["errors"],"Review the complete draft.")
    check(validate(db,user,data["history"])==data["preview"],"Review updated balances before posting.")
    for r in data["preview"]["rows"]:
        jid=None
        if r["lines"]:
            details=dict(method=r.get("method",""),category=r.get("category",""))
            kind="history "+r["kind"]
            parent=None
            if r["kind"]=="reverse":
                original=db.scalar(select(Journal).where(Journal.event_key=="history:"+r["original"]))
                check(original,"Missing original posting.")
                parent=original.id
                if original.kind=="history expense":
                    kind="history expense reversal"
            j=ledger.post(db,user,kind,"history:"+r["source"],evidence(r),
                          day(r["day"]),r["lines"],details,member=r["member"],parent=parent)
            jid=j.id
        blob=archive.seal(db,encode(r))
        if db.get_bind().dialect.name=="mysql":
            result=db.execute(text("CALL history_append(:uid,:sid,:src,:member,:jid,:payload)"),
                dict(params(db,user),src=r["source"],member=r["member"],jid=jid,payload=blob))
            if result.rowcount!=1:
                raise Denied()
        else:
            db.add(HistoricalRecord(source=r["source"],member=r["member"],actor=user.id,
                                    journal=jid,created_at=now(),encrypted=blob))
        if r.get("replaces"):
            cancel=dict(source="EDIT-"+archive.digest(r["source"].encode())[:56],member=r["member"],
                        starts=None,ends=None,cancels=r["replaces"])
            changes=dict(kind="period_change",member=r["member"],source=cancel["source"],day=r["day"],
                         original=r["replaces"],reason=r["reason"],lines={})
            encrypted=archive.seal(db,encode(changes))
            if db.get_bind().dialect.name=="mysql":
                result=db.execute(text("CALL history_append(:uid,:sid,:source,:member,NULL,:blob)"),
                                  dict(params(db,user),**cancel,blob=encrypted))
                if result.rowcount!=1:
                    raise Denied()
                result=db.execute(text("CALL history_period(:uid,:sid,:source,:member,NULL,NULL,:cancels)"),
                                  dict(params(db,user),**cancel))
                if result.rowcount!=1:
                    raise Denied()
            else:
                db.add(HistoricalRecord(source=cancel["source"],member=r["member"],actor=user.id,
                                        created_at=now(),encrypted=encrypted))
                db.flush()
                db.add(HistoricalPeriod(**cancel))
        if r["kind"]=="membership" or r.get("cancel_period"):
            start=day(r["start"]+"-01") if r.get("status")=="eligible" else None
            end=day(r["last"]+"-01") if start and r.get("last") else None
            values=dict(source=r["source"],member=r["member"],starts=start,ends=end,cancels=r.get("cancel_period"))
            if db.get_bind().dialect.name=="mysql":
                result=db.execute(text("CALL history_period(:uid,:sid,:source,:member,:starts,:ends,:cancels)"),
                                  dict(params(db,user),**values))
                if result.rowcount!=1:
                    raise Denied()
            else:
                db.flush()
                db.add(HistoricalPeriod(**values))
        db.add(AuditEvent(actor=user.id,action="history."+r["kind"],entity="import_batches",
            entity_id=b.id,request_key="history:"+r["source"],occurred_at=now(),
            changes=dict(original=r.get("original") or r.get("replaces"),source=r["source"],business_date=r["day"],
                         journal=jid,digest=archive.digest(encode(r)))))
    b.confirmed_at,b.confirmed_by=now(),user.id
    db.flush()
    if any(r["kind"] in ("membership","contribution","reverse") for r in data["preview"]["rows"]):
        from app.modules.members.overview import publish
        publish(db,user)
    return data["preview"]["rows"]



def register(rows,uid,through=None):
    result={}
    for p in periods(rows,uid):
        if p["status"]!="eligible":
            continue
        key=day(p["start"]+"-01")
        while key<LIVE:
            m=key.isoformat()[:7]
            if eligible(p,m) and key<=(through or ledger.today()):
                result[m]=dict(due=p["rate"],paid=0)
            key=fund.following(key)
    for x in rows:
        if x["kind"]=="contribution" and x["member"]==uid:
            for m,amount in split(x).items():
                item=result.setdefault(m,dict(paid=0))
                item.update(due=x["rate"],paid=item["paid"]+amount)
    return result


def loan_totals(rows,loan):
    payments=[x for x in rows if x["kind"]=="repayment" and x["original"]==loan["source"]]
    received=sum(x["interest"] for x in payments)
    agreed=loan.get("agreed_interest")
    principal=outstanding(rows,loan)
    total=sum(x["amount"] for x in payments)
    expected=None if agreed in (None,"") else loan["amount"]+agreed
    status=("Needs reconciliation" if expected is None else "Repaid" if total==expected
            else "Partly repaid" if total else "Unpaid")
    return dict(principal=principal,repaid=loan["amount"]-principal,expected=expected,
                status=status,received=received,total=total,
                interest=None if agreed in (None,"") else agreed-received)


def summary(db,user,rows):
    uid=user.id
    history=register(rows,uid)
    current=fund.history(db,uid)
    paid=sum(x["paid"] for x in history.values())
    all_months=list(history.values())+list(current)
    ps=sorted(periods(rows,uid),key=lambda r:r["day"])
    return dict(periods=ps,days=sum(((day(p["end"]) if p["end"] else ledger.today())-day(p["day"])).days+1 for p in ps),
        historical=paid,lifetime=paid+sum(r["paid"] for r in current),count=len(all_months),
        full=sum(r["paid"]==r["due"] for r in all_months),
        partial=sum(0<r["paid"]<r["due"] for r in all_months),
        pending=sum(r["paid"]==0 for r in all_months),months=history,
        loans=[(r,loan_totals(rows,r)) for r in rows if r["kind"]=="loan" and r["member"]==uid])


def filtered(rows,query):
    q=query.get("q","").casefold()
    return [r for r in rows if (not query.get("method") or r.get("method")==query["method"])
            and (not query.get("from") or r["day"]>=query["from"])
            and (not query.get("to") or r["day"]<=query["to"])
            and (not query.get("donor") or query["donor"].casefold() in r.get("donor","").casefold())
            and (not query.get("kind") or r["kind"]==query["kind"])
            and q in " ".join(str(r.get(k,"")) for k in ("member","source","donor","purpose","category","reference")).casefold()]


def panel(db,user,admin,name,batch,year,query):
    manage=name in ("records","donations")
    if manage and not admin:
        raise Denied()
    all_rows=records(db,user,admin)
    rows=active(all_rows)
    result=dict(past=summary(db,user,rows),my_history=[r for r in rows if r["member"]==user.id
        and r["kind"] in ("loan","repayment","contribution")])
    if admin:
        result["hist_totals"]={kind:sum(r["amount"] for r in rows if r["kind"]==kind)
                               for kind in ("donation","income","contribution")}
    from . import history_display as ui
    result.update(ui=ui)
    if name=="register-year" or manage:
        cycle=query.get("cycle")=="sep"
        start=date(min(year,9998),9 if cycle else 1,1)
        months=[]
        for _ in range(12):
            months.append(start.isoformat()[:7])
            start=fund.following(start)
        result.update(hist_months=months,hist_grid={uid:register(rows,uid) for uid in sorted({
            r["member"] for r in rows if r["kind"]=="membership"})})
    if not manage:
        return result
    tab=query.get("tab","donation" if name=="donations" else "membership")
    check(tab in FIELDS or tab in ("audit","reconcile"),"Unknown section.")
    people=candidates(db,user)
    if tab=="contribution" and not batch:
        uid=next((i for i in people if str(i)==query.get("uid")),None)
        annual=register(rows,uid) if uid else {}
        # Joining dates and contribution windows are separate historical facts.
        membership=periods(rows,uid) if uid else []
        result['missing_membership']=bool(uid and not membership)
        warnings={}
        for month in months:
            if month in annual:
                continue
            if month<START.isoformat()[:7] or month>=LIVE.isoformat()[:7]:
                warnings[month]="Outside the historical calendar."
            elif not membership:
                warnings[month]="No historical membership recorded."
            elif not any(p["day"][:7]<=month<=(p["end"] or "9999-12")[:7] for p in membership):
                warnings[month]="Outside the recorded membership period."
            elif not any(eligible(p,month) for p in membership):
                warnings[month]="Membership recorded, but contributions are not eligible this month."
            else:
                warnings[month]="This month is not yet open."
        result["month_warnings"]=warnings
        receipts=defaultdict(list)
        for row in rows:
            if row["kind"]=="contribution" and row["member"]==uid:
                for month,part in split(row).items():
                    receipts[month].append((row,part))
        result.update(chosen=uid,receipts=receipts,annual_cells=annual,annual_paid=sum(
            cell["paid"] for m,cell in annual.items() if m.startswith(str(year)+"-")))
    selected=filtered(all_rows if tab=="audit" else rows,query)
    if tab in FIELDS:
        selected=[r for r in selected if r["kind"]==tab]
    totals=defaultdict(int)
    for r in selected:
        if r["kind"] in ("donation","income"):
            for k in ("Lifetime",r["day"][:4],r["day"][:7]):
                totals[k]+=r["amount"]
    result.update(tab=tab,people=people,fields_by_kind=FIELDS,record_rows=selected,
                  ui=ui,money=ui.money,choices=rows,
                  hist_balance=ledger.balances(db),hist_groups=dict(totals),
                  principal={x["source"]:loan_totals(rows,x) for x in rows if x["kind"]=="loan"})
    saved=query.get("saved","")
    if not batch and re.fullmatch(r"[1-9][0-9]{0,17}",saved):
        result["saved_batch"]=db.scalar(select(Batch.id).where(Batch.id==int(saved),
            Batch.submitted_by==user.id,Batch.confirmed_by==user.id,Batch.confirmed_at.is_not(None)))
    if tab=="audit":
        result["batches"]=[b for b in db.scalars(select(Batch).where(Batch.submitted_by==user.id)
                              .order_by(Batch.id.desc())) if isinstance(archive.read(db,b),dict)]
    if batch:
        result["draft"],result["content"]=review(db,user,batch)
        result["tab"]=result["content"]["history"][0]["kind"]
    return result



def report_items(db,user,admin,year):
    rows=active(records(db,user,admin))
    result=[]
    for uid in sorted({r["member"] for r in rows if r["kind"]=="membership"}):
        for m,item in register(rows,uid).items():
            if int(m[:4])!=year:
                continue
            events=[dict(date=r["day"],method="Historical "+r["method"],amount=split(r)[m])
                    for r in rows if r["kind"]=="contribution" and r["member"]==uid and m in split(r)]
            pending=item["due"]-item["paid"]
            status="Paid" if not pending else "Partial" if item["paid"] else "Pending"
            result.append(dict(item,member=uid,month=day(m+"-01"),pending=pending,
                               status="Historical "+status,events=events))
    return result
