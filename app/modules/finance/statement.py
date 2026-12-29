"""Primary-only presentation of immutable journal entries."""
from collections import defaultdict
from sqlalchemy import select

from app.modules.identity.models import User
from app.modules.operations import history
from .upi_models import Submission


def presentation(db,user,lines,query):
    history.primary(db,user)
    historical={r["journal"]:r for r in history.records(db,user,True) if r.get("journal")}
    names={uid:f"{first} {last}" for uid,first,last in db.execute(select(User.id,User.first,User.last))}
    proofs=dict(db.execute(select(Submission.order_id,Submission.id).where(Submission.status=="APPROVED")).all())
    groups=defaultdict(list)
    for j,line in lines:
        groups[j].append(line)
    choices=defaultdict(set)
    transactions=[]
    search=query.get("q","").strip().casefold()
    for j,parts in groups.items():
        original=historical.get(j.id,{})
        member=names.get(j.member)
        person=(f"{member} #{j.member}" if member else original.get("donor") or original.get("responsible")
                or names.get(j.actor) or "Not available")
        event="Cash to Bank Transfer" if j.kind=="deposit" else j.kind.title()
        if not member and not original.get("donor") and not original.get("responsible") and j.actor in names:
            person="Recorded by "+person
        method=(original.get("method") or j.details.get("method") or j.details.get("asset")
                or ("Cash to bank" if j.kind=="deposit" else None))
        if not method and not original and j.evidence.partition(":")[0] in ("BANK","CASH"):
            method=j.evidence.partition(":")[0]
        if not method or method=="UNKNOWN":
            method="Not available"
        reference=original.get("reference") if original else j.details.get("cash_ref") or j.evidence
        if j.kind=="advance allocation":
            reference=f"TF-{j.parent}"
        assets={"bank","cash","clearing","unallocated"}
        movement=sum(l.delta for l in parts if l.account in assets)
        direction=("Internal transfer" if j.kind in ("deposit","settle","history allocate") else
                   "Incoming" if movement>0 else "Outgoing" if movement<0 else "Internal allocation")
        source=[l.account for l in parts if l.delta<0]
        destination=[l.account for l in parts if l.delta>0]
        filters=dict(year=str(j.business_date.year),period=str(j.business_date.month),
                     person=person,event=event,method=method)
        for field,value in filters.items():
            choices[field].add(value)
        choices["account"].update(source+destination)
        if any(query.get(k) and not (k=="period" and query[k]=="0") and query[k]!=v for k,v in filters.items()):
            continue
        if query.get("account") and query["account"] not in source+destination:
            continue
        if search not in " ".join([*filters.values(),*source,*destination,direction,
                                   reference or "",f"TF-{j.id}",names.get(j.actor,"")]).casefold():
            continue
        transactions.append(dict(j=j,person=person,event=event,method=method,direction=direction,
            reference=reference,source=source,destination=destination,parts=parts,
            proof=proofs.get(j.order_id),attachment=original.get("attachment"),note=original.get("evidence"),
            receipt=j.member and j.kind in ("collection","advance","refund","repay","disburse",
                                           "history contribution","history loan","history repayment")))
    transactions.sort(key=lambda t:(t["j"].business_date,t["j"].id),reverse=True)
    return dict(transactions=transactions,ledger_choices=choices)
