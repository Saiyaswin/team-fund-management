"""Read-only member statements. Keep receipts separate from month allocations."""
from collections import defaultdict
from datetime import date
from sqlalchemy import select

from app.modules.contributions import service as fund
from app.modules.finance import advances
from app.modules.finance.models import Journal, Split, CashSubmission, Order
from app.modules.finance.upi_models import Submission
from app.modules.operations import history as past

TITLES = {"collection":"Monthly contribution", "advance":"Advance payment",
          "refund":"Refund", "disburse":"Loan disbursement", "repay":"Loan repayment",
          "contribution":"Historical contribution", "loan":"Loan disbursement",
          "repayment":"Loan repayment", "reverse":"Correction"}


def transaction(key, kind, day, amount, method, ref=None, status="Verified", historical=False):
    return dict(key=key, title=TITLES[kind], day=day, amount=amount, method=method or "Unknown",
                ref=ref, status=status, historical=historical, advance=kind=="advance",
                direction="Received" if kind in ("refund","loan","disburse") else "Paid",
                parts=defaultdict(int), reserved=defaultdict(int))


def historical_transactions(rows):
    originals={r["source"]:r for r in rows if r["kind"] in ("contribution","loan","repayment")}
    reversed_keys={r["original"] for r in rows if r["kind"]=="reverse"}
    for r in rows:
        kind=r["kind"]
        original=originals.get(r.get("original"))
        if r["source"] not in originals and not (kind=="reverse" and original):
            continue
        status="Reversed" if r["source"] in reversed_keys else "Finalized"
        tx=transaction(f"TF-{r['journal']}",kind,past.day(r["day"]),r["amount"],
                       r.get("method"),r.get("reference"),status,True)
        tx["receipt"]=r["journal"]
        if kind=="contribution":
            tx["parts"].update({past.day(k+"-01"):v for k,v in past.split(r).items()})
        if original:
            tx["related"]=f"TF-{original['journal']}"
        if kind=="reverse":
            tx.update(direction="Reversal",status="Posted")
        if kind=="repayment":
            tx.update(principal=r["principal"],interest=r["interest"])
        yield tx


def transactions(db,user,rows,historical):
    uid=user.id
    months={r["id"]:r["month"] for r in rows}
    result=list(historical_transactions(historical))
    by_id={}
    stmt=(select(Journal,Submission.id,Submission.paid_on)
          .outerjoin(Submission,(Submission.order_id==Journal.order_id) &
                     (Submission.member==uid) & (Submission.status=="APPROVED"))
          .where(Journal.member==uid,Journal.kind.in_(("collection","refund","advance","repay","disburse"))))
    for j,proof,paid_on in db.execute(stmt):
        d=j.details
        asset,_,ref=j.evidence.partition(":")
        tx=transaction(f"TF-{j.id}",j.kind,paid_on or j.business_date,j.amount,
                       d.get("method") or d.get("asset") or asset,d.get("cash_ref") or ref)
        tx.update(proof=proof,receipt=j.id)
        if j.loan:
            tx["loan"]=j.loan
        if j.parent:
            tx["related"]=f"TF-{j.parent}"
        if j.kind=="repay":
            tx.update(principal=d["principal"],interest=d["interest"])
        by_id[j.id]=tx
        result.append(tx)
    parts=(select(Split,Journal.kind,Journal.parent).join(Journal,Journal.id==Split.journal)
           .where(Journal.member==uid))
    for split,kind,parent in db.execute(parts):
        tx=by_id.get(parent if kind=="advance allocation" else split.journal)
        if tx and split.obligation_id in months:
            tx["parts"][months[split.obligation_id]]+=split.amount
    for j,key,amount in advances.remaining_parts(db,[uid]):
        by_id[j.id]["reserved"][key]+=amount
    for tx in by_id.values():
        if tx["advance"]:
            reserved=sum(tx["reserved"].values())
            tx.update(balance=reserved,allocated=tx["amount"]-reserved,
                      allocation="Fully allocated" if not reserved else
                      "Reserved" if reserved==tx["amount"] else "Partially allocated")

    verified={}
    for s in db.scalars(select(fund.Settlement).join(fund.Obligation)
                        .where(fund.Obligation.member==uid).order_by(fund.Settlement.id)):
        local=s.paid_at.astimezone(fund.IST)
        if s.source not in verified:
            tx=transaction(f"Allocation {s.id}","collection",local.date(),0,s.method,s.source)
            tx.update(clock=local.strftime("%I:%M %p IST"))
            verified[s.source]=tx
            result.append(tx)
        tx=verified[s.source]
        tx["amount"]+=s.amount
        tx["parts"][months[s.obligation_id]]+=s.amount

    # Unverified claims have no effect on paid, reserved or pending balances.
    for model,method in ((Submission,"UPI"),(CashSubmission,"CASH")):
        query=(select(model,Order).join(Order,Order.id==model.order_id)
               .where(Order.member==uid,model.status!="APPROVED"))
        if model is Submission:
            query=query.where(Submission.member==uid)
        for claim,order in db.execute(query):
            upi=model is Submission
            kind="repay" if "loan" in order.items[0] else "collection" if "id" in order.items[0] else "advance"
            tx=transaction(f"Order {order.id}",kind,claim.paid_on if upi else claim.day,
                           order.amount,method,claim.utr if upi else None,claim.status.title())
            tx.update(proof=claim.id if upi else None,direction="Reported",claim=True)
            for item in order.items:
                key=months.get(item.get("id")) or (past.day(item["month"]) if item.get("month") else None)
                if key:
                    tx["parts"][key]+=item["amount"]
            result.append(tx)
    return sorted(result,key=lambda t:(t["day"],t["key"]),reverse=True)


def timeline(items,query):
    options={k:sorted({t[k] for t in items}) for k in ("title","method","status")}
    if any(t.get("interest") for t in items):
        options["title"].append("Interest payment")
    search=query.get("q","").strip().casefold()
    matches=[]
    for t in items:
        if any(query.get(k) and query[k]!=t[k] and not (
                k=="title" and query[k]=="Interest payment" and t.get("interest")) for k in options):
            continue
        if query.get("year") and str(t["day"].year)!=query["year"]:
            continue
        if int(query.get("period",0)) not in (0,t["day"].month):
            continue
        terms=[t[k] for k in ("key","title","ref","method","status","direction")]
        terms.extend([t["day"].strftime("%d %B %Y"),fund.money(t["amount"]).replace(",",""),
                      "Historical" if t["historical"] else "Website",*t["parts"]])
        if search in " ".join(str(v) for v in terms if v).casefold():
            matches.append(t)
    page=int(query.get("pg",1))
    return dict(options=options,feed=matches[(page-1)*20:page*20],count=len(matches),
                pg=page,more=len(matches)>page*20)


def cards(items,report,uid,year):
    cells=[]
    for m in range(1,13):
        key=date(year,m,1)
        if key<past.START:
            continue
        row=report["grid"].get(uid,{}).get(m)
        details=[(t,t["parts"].get(key,0),t["reserved"].get(key,0)) for t in items
                 if (key in t["parts"] or key in t["reserved"]) and t["status"]!="Reversed"]
        credit=report["credits"].get((uid,m),0)
        status=row["status"] if row else report["missing"][uid,m]
        if (credit and not row) or (row and not row["pending"] and any(
                t["advance"] and part and not t.get("claim") for t,part,_ in details)):
            status="Advance paid"
        cells.append(dict(month=key,status=status,paid=row["paid"] if row else 0,
                          due=row["due"] if row else None,credit=credit,details=details))
    return cells


def cycle_info(db,user,context):
    """Display metadata only. Existing payment forms supply every payable input."""
    result={}
    for r in fund.history(db,user.id):
        advance=any("advance" in e["method"].lower() for e in r["events"])
        status="Advance paid" if advance and not r["pending"] else r["status"]
        result[r["month"]]=status+" / "+fund.money(r["due"])
    for r in context.get("reconciliation",[]):
        status="Partially paid" if r["amount"] else "Advance paid"
        result[r["month"]]=status+" / "+fund.money(r["rate"])
    for key in context.get("reserved",[]):
        result[key]="Awaiting verification"
    rows=past.active(past.records(db,user))
    spans=past.periods(rows,user.id)
    for m,item in past.register(rows,user.id).items():
        status="Paid" if item["paid"]==item["due"] else "Partially paid" if item["paid"] else "Pending"
        result.setdefault(past.day(m+"-01"),status+" / "+fund.money(item["due"]))
    if spans:
        for year in {r["month"].year for r in context.get("offers",[])} | {context["today"].year} | {d.year for d in result}:
            for i in range(1,13):
                key=date(year,i,1)
                if not any(past.eligible(p,key.isoformat()[:7]) for p in spans):
                    result.setdefault(key,"Ineligible")
    return result
