from calendar import month_abbr
from collections import defaultdict
from datetime import date
from sqlalchemy import select,func
from app.modules.contributions import service as fund
from app.modules.finance.models import Journal, Line, Entry, Request
from app.modules.finance.ledger import ACCOUNTS, today
from app.modules.identity.security import Denied

PERSONAL=dict(monthly="Monthly contributions",annual="Annual contributions",member="Member payments",
              pending="Pending contributions",register="Annual register")
STAFF=dict(cash="Cash collections",online="Online payments",expenses="Expenses",loans="Loan statement",
           interest="Interest",borrowers="Borrower balances",ledger="Fund Transactions",
           transfers="Cash to bank transfers",bank="Bank reconciliation",balance="Fund balance")


def available(officer):
    return PERSONAL|STAFF if officer else PERSONAL


def register(db,year,uid):
    data=fund.report(db,year,uid)
    rows=[["Member",*month_abbr[1:],"Paid","Pending","Clearance"]]
    for member,months in data["grid"].items():
        totals=data["individual"][member]
        row=[member]
        for m in range(1,13):
            item=months.get(m)
            credit=data["credits"].get((member,m),0)
            label=f"Advance credit {fund.money(credit)}" if credit else ""
            if not item:
                row.append(label or "-")
                continue
            parts=[item["status"],f"{item['paid']}/{item['due']}"]
            parts.extend(f"{e['date']} {e['method']} {e['amount']}" for e in item["events"])
            row.append(" | ".join(parts+([label] if label else [])))
        rows.append(row+[totals["paid"],totals["pending"],"Unissued" if not months else "Pending" if totals["pending"] else "Cleared"])
    for key in ("due","paid","pending"):
        rows.append([key.title()+" (paise)",*[r[key] for r in data["monthly"]],data["annual"][key]])
    return rows


def build(db,user,officer,manage,kind,year,month):
    if kind not in available(officer):
        raise Denied()
    uid=None if manage or officer else user.id
    if kind=="register":
        return register(db,year,uid)
    if kind in PERSONAL:
        items=fund.history(db,uid,year)
        if kind=="monthly":
            items=[r for r in items if r["month"].month==month]
        if kind=="pending":
            items=[r for r in items if r["pending"]]
        if kind=="member":
            return [["Member","Period","Date","Method","Net paise"]]+[
                [r["member"],r["month"],e["date"],e["method"],e["amount"]] for r in items for e in r["events"]]
        sums=fund.totals(items)
        return ([["Member","Period","Due","Paid","Pending","Status"]]+
                [[r["member"],r["month"],r["due"],r["paid"],r["pending"],r["status"]] for r in items]+
                [["Total paise","",sums["due"],sums["paid"],sums["pending"],""]])
    start,end=date(year,1,1),date(year,12,31)
    if kind=="transfers":
        return [["ID","Date","Reference","Cash out (paise)","Bank in (paise)","Admin"]]+[
            [j.id,j.business_date,j.evidence,-j.amount,j.amount,j.actor] for j in db.scalars(
                select(Journal).where(Journal.kind=="deposit",Journal.business_date.between(start,end)).order_by(Journal.id))]
    if kind=="bank":
        rows=[["Statement","Date","Reference","Net paise","Match","Investigation"]]
        for e in db.scalars(select(Entry).where(Entry.booked_on.between(start,end)).order_by(Entry.id)):
            rows.append([e.id,e.booked_on,e.ref,e.delta,e.matched or "Unmatched","Opened" if e.notes else "-"])
        unmatched=(select(Journal,Line).join(Line).outerjoin(Entry,Entry.matched==Line.id)
                   .where(Line.account=="bank",Entry.id.is_(None),Journal.business_date.between(start,end)))
        for j,l in db.execute(unmatched):
            rows.append(["Missing",j.business_date,j.evidence,l.delta,f"Line {l.id}","-"])
        return rows
    if kind=="balance":
        totals=dict.fromkeys(ACCOUNTS,0)
        for account,amount in db.execute(select(Line.account,func.sum(Line.delta)).join(Journal)
                                         .where(Journal.business_date<=end).group_by(Line.account)):
            totals[account]=int(amount)
        if sum(totals.values()):
            raise Denied(409,"Reconciliation required.")
        return [["Account","Signed paise","As of"]]+[[k,v,min(end,today())] for k,v in totals.items()]+[
            ["Available",totals["cash"]+totals["bank"]+totals["advances"],min(end,today())]]
    if kind in ("loans","borrowers"):
        grouped=defaultdict(lambda:[0,0])
        stmt=(select(Journal.member,Journal.loan,Line.account,func.sum(Line.delta)).join(Line)
              .where(Journal.business_date<=end,Line.account.in_(("principal","interest_due")))
              .group_by(Journal.member,Journal.loan,Line.account))
        for member,loan,account,total in db.execute(stmt):
            grouped[(member,loan if kind=="loans" else "All")][int(account=="interest_due")]+=int(total)
        rows=[["Borrower","Loan","Principal","Interest due","Due date","Status"]]
        for (member,loan),(p,i) in grouped.items():
            due="-"
            if kind=="loans":
                due=db.scalar(select(Journal).where(Journal.loan==loan,Journal.kind=="disburse")).details["due"]
            status="Closed" if p+i==0 else "Overdue" if due!="-" and due<min(today(),end).isoformat() else "Open"
            rows.append([member,loan,p,i,due,status])
        return rows
    events=Journal.business_date.between(start,end)
    if kind in ("ledger","interest"):
        stmt=select(Journal,Line).join(Line).where(events).order_by(Journal.id,Line.id)
        if kind=="interest":
            stmt=stmt.where(Line.account.in_(("interest","interest_due")))
        return [["Journal","Date","Event","Account","Debit","Credit","Member"]]+[
            [j.id,j.business_date,j.kind,l.account,max(l.delta,0),max(-l.delta,0),j.member or "-"]
            for j,l in db.execute(stmt)]
    rows=[["Journal","Date","Type","Member","Method or category","Net paise"]]
    for j in db.scalars(select(Journal).where(events).order_by(Journal.id)):
        if kind=="expenses" and j.kind in ("expense","expense reversal"):
            original=db.get(Journal,j.parent) if j.parent else j
            label=original.details["category"]
        elif kind in ("cash","online") and (j.kind in ("collection","refund") or
                                           (j.kind=="advance" and j.details.get("method")=="CASH")):
            original=db.get(Journal,j.parent) if j.parent else j
            label=original.details["method"]
            if (kind=="cash")!=(label=="CASH"):
                continue
        else:
            continue
        rows.append([j.id,j.business_date,j.kind,j.member or "-",label,-j.amount if j.parent else j.amount])
    rows.append(["Total","","","","",sum(r[-1] for r in rows[1:])])
    return rows
