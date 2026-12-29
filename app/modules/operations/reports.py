from calendar import month_abbr
from collections import defaultdict
from datetime import date
from sqlalchemy import select,func
from app.modules.contributions import service as fund
from . import history
from app.modules.finance.models import Journal, Line, Entry, Request, Split
from app.modules.finance.ledger import ACCOUNTS, today
from app.modules.identity.security import Denied

PERSONAL=dict(monthly="Monthly contributions",annual="Annual contributions",member="Member payments",
              pending="Pending contributions",register="Annual Reports")
STAFF=dict(donations="Donations",income="Other income",cash="Cash collections",online="Online payments",expenses="Expenses",loans="Loan statement",
           interest="Interest",borrowers="Borrower balances",ledger="Fund Transactions",
           transfers="Cash to bank transfers",bank="Bank reconciliation",balance="Fund balance")


def available(officer):
    return PERSONAL|STAFF if officer else PERSONAL


def payment_dates(db,grid,year,uid):
    # An advance split is posted at cycle opening. Its parent is the original receipt.
    from sqlalchemy.orm import aliased
    parent=aliased(Journal)
    events=defaultdict(list)
    query=(select(fund.Obligation.member,fund.Cycle.month,Split,Journal,parent.business_date)
           .join_from(Split,fund.Obligation,Split.obligation_id==fund.Obligation.id)
           .join(fund.Cycle,fund.Cycle.id==fund.Obligation.cycle_id)
           .join(Journal,Journal.id==Split.journal)
           .outerjoin(parent,(parent.id==Journal.parent)&(parent.member==Journal.member))
           .where(fund.Cycle.month.between(date(year,1,1),date(year,12,31)),
                  Journal.member==fund.Obligation.member))
    if uid is not None:
        query=query.where(fund.Obligation.member==uid)
    for member,key,split,j,original in db.execute(query):
        events[member,key.month].append(dict(amount=split.amount,method=split.method,
            date=original if j.kind=="advance allocation" else j.business_date))
    query=(select(fund.Obligation.member,fund.Cycle.month,fund.Settlement)
           .join_from(fund.Settlement,fund.Obligation)
           .join(fund.Cycle,fund.Cycle.id==fund.Obligation.cycle_id)
           .where(fund.Cycle.month.between(date(year,1,1),date(year,12,31))))
    if uid is not None:
        query=query.where(fund.Obligation.member==uid)
    for member,key,part in db.execute(query):
        events[member,key.month].append(dict(amount=part.amount,method=part.method,
            date=part.paid_at.astimezone(fund.IST).date()))
    for member,cells in grid.items():
        for month,item in cells.items():
            parts=events.get((member,month),item["events"])
            if sum(e["amount"] for e in parts)!=item["paid"]:
                raise Denied(409,"Payment dates require reconciliation.")
            for e in parts:
                if isinstance(e["date"],str):
                    e["date"]=date.fromisoformat(e["date"]) if e["date"] else None
                e["label"]=e["date"].strftime("%d-%b-%Y") if e["date"] else "Date unavailable"
            parts.sort(key=lambda e:e["date"] or date.max)
            item["events"]=parts
            balance=0
            item["completed"]=None
            for e in parts:
                balance+=e["amount"]
                if balance<item["due"]:
                    item["completed"]=None
                elif balance-e["amount"]<item["due"]:
                    item["completed"]=e["label"]


def annual_grid(db,user,year,manage,officer,originals=None):
    uid=None if manage or officer else user.id
    data=fund.report(db,year,uid)
    grid=data["grid"]
    rows=history.active(history.records(db,user,officer,statement=not officer) if originals is None else originals)
    periods=defaultdict(list)
    events=defaultdict(list)
    for r in rows:
        if r["kind"]=="membership":
            periods[r["member"]].append(r)
        elif r["kind"]=="contribution":
            for month,value in history.split(r).items():
                events[r["member"],month].append(dict(date=r["day"],amount=value,
                    method="Historical "+r.get("method","Unknown")))
    if uid is not None:
        grid.setdefault(uid,{})
    for member,spans in periods.items():
        cells=grid.setdefault(member,{})
        for month,item in history.register(rows,member).items():
            key=history.day(month+"-01")
            if key.year!=year or key.month in cells:
                continue
            pending=item["due"]-item["paid"]
            status="Paid" if not pending else "Partially paid" if item["paid"] else "Pending"
            cells[key.month]=dict(item,pending=pending,status=status,events=events[member,month])
    payment_dates(db,grid,year,uid)
    missing={}
    current=today().replace(day=1)
    policy=db.scalar(select(fund.Policy))
    admins=set(db.scalars(select(fund.AdminSlot.user_id))) if policy and not policy.admins_pay else set()
    approved=dict(db.execute(select(fund.User.id,fund.User.decided_at).where(
        True if uid is None else fund.User.id==uid)).all())
    for member,cells in grid.items():
        spans=periods[member]
        joined=fund.month(approved[member]) if approved.get(member) else None
        for m in range(1,13):
            key=date(year,m,1)
            if m in cells:
                continue
            marker=key.isoformat()[:7]
            belongs=any(p["day"][:7]<=marker<=(p.get("end") or "9999-12")[:7] for p in spans)
            eligible=any(history.eligible(p,marker) for p in spans)
            if key<history.START:
                label="Outside reporting period"
            elif key<history.LIVE and not spans:
                label="Historical information unavailable" if key<=current else "Not yet due"
            elif spans and not eligible:
                label="Not eligible" if belongs else "Not a member"
            elif key>=history.LIVE and not spans and (not joined or key<joined):
                label="Not a member"
            elif key>=history.LIVE and (member in admins or policy and not policy.join_month and joined==key):
                label="Not eligible"
            elif key>current or key>=history.LIVE and (not policy or key<policy.start):
                label="Not yet due"
            else:
                label="Unissued"
            missing[member,m]=label
    data.update(missing=missing,individual={k:fund.totals(v.values()) for k,v in grid.items()},
                monthly=[fund.totals([v[m] for v in grid.values() if m in v]) for m in range(1,13)])
    data["annual"]=fund.totals(data["monthly"])
    return data


def register(data):
    rows=[["Member",*month_abbr[1:],"Paid","Pending","Clearance"]]
    for member,months in data["grid"].items():
        totals=data["individual"][member]
        row=[member]
        for m in range(1,13):
            item=months.get(m)
            credit=data["credits"].get((member,m),0)
            label=f"Advance credit INR {fund.money(credit)[1:]}" if credit else ""
            if not item:
                row.append(" | ".join(filter(None,[data["missing"][member,m],label])))
                continue
            parts=[item["status"],f"{item['paid']}/{item['due']}"]
            if item["completed"] and len(item["events"])>1:
                parts.append("Completed "+item["completed"])
            parts.extend(f"{e['label']} {e['method']} {e['amount']}" for e in item["events"])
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
        return register(annual_grid(db,user,year,manage,officer))
    if kind in PERSONAL:
        items=fund.history(db,uid,year)+history.report_items(db,user,officer,year)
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
    if kind in ("donations","income"):
        selected="donation" if kind=="donations" else "income"
        events=[r for r in history.active(history.records(db,user,True)) if r["kind"]==selected and r["day"][:4]==str(year)]
        return [["Date","Receipt","Donor or category","Method","Paise"]]+[
            [r["day"],f"TF-{r['journal']}",r.get("donor") or r.get("category") or r["member"],r["method"],r["amount"]]
            for r in events]+[["Total","","","",sum(r["amount"] for r in events)]]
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
              .where(Journal.loan.is_not(None),Journal.business_date<=end,Line.account.in_(("principal","interest_due")))
              .group_by(Journal.member,Journal.loan,Line.account))
        for member,loan,account,total in db.execute(stmt):
            grouped[(member,loan if kind=="loans" else "All")][int(account=="interest_due")]+=int(total)
        rows=[["Borrower","Loan","Principal","Interest due","Due date","Status","Historical total paid (paise)",
               "Historical principal paid (paise)","Historical interest received (paise)"]]
        for (member,loan),(p,i) in grouped.items():
            due="-"
            if kind=="loans":
                due=db.scalar(select(Journal).where(Journal.loan==loan,Journal.kind=="disburse")).details["due"]
            status="Closed" if p+i==0 else "Overdue" if due!="-" and due<min(today(),end).isoformat() else "Open"
            rows.append([member,loan,p,i,due,status,"-","-","-"])
        past=history.active([r for r in history.records(db,user,True) if r["day"]<=end.isoformat()])
        for loan in past:
            if loan["kind"]=="loan":
                due=loan["maturity"] or "-"
                totals=history.loan_totals(past,loan)
                interest=totals["interest"]
                status=totals["status"]
                if (totals["principal"] or interest) and due!="-" and due<min(today(),end).isoformat():
                    status="Overdue"
                rows.append([loan["member"],"Historical "+loan["source"],totals["principal"],
                             "Unassessed" if interest is None else interest,due,status,
                             totals["total"],totals["repaid"],totals["received"]])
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
        if kind=="expenses" and j.kind in ("expense","expense reversal","history expense","history expense reversal"):
            original=db.get(Journal,j.parent) if j.parent else j
            label=original.details["category"]
        elif kind in ("cash","online") and (j.kind in ("collection","refund","history repayment","history reverse") or
                                           (j.kind=="advance" and j.details.get("method")=="CASH")):
            original=db.get(Journal,j.parent) if j.parent else j
            if j.kind=="history reverse" and original.kind!="history repayment":
                continue
            label=original.details["method"]
            if original.kind=="history repayment" and label=="UNKNOWN":
                continue
            if (kind=="cash")!=(label=="CASH"):
                continue
        else:
            continue
        rows.append([j.id,j.business_date,j.kind,j.member or "-",label,-j.amount if j.parent else j.amount])
    rows.append(["Total","","","","",sum(r[-1] for r in rows[1:])])
    return rows
