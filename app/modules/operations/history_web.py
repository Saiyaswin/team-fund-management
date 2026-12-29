from typing import Literal
from fastapi import Request,Depends
from pydantic import Field
from sqlalchemy.exc import IntegrityError

from app.modules.identity.inputs import Input
from app.modules.identity.security import Denied
from app.modules.identity.web import db_for,payload,reauthenticate
from app.modules.finance.ledger import lock
from . import history as h,documents,history_display as ui,history_evidence


class Draft(Input):
    currency:Literal['INR']|None=None
    rows:list[dict[str,str]]=Field(min_length=1,max_length=300)


class Membership(Input):
    member:int=Field(gt=0,lt=2**63)
    day:str
    status:Literal["active","inactive"]
    previous:str=Field(default="",max_length=64)


class Confirm(Input):
    uid:int=Field(gt=0,lt=2**63)
    digest:str=Field(pattern="^[0-9a-f]{64}$")
    verified:Literal["yes"]


def spreadsheet(raw,kind):
    h.check(kind in h.FIELDS,"Unknown template.")
    fields=h.FIELDS[kind]
    try:
        rows=documents.read_book(raw,width=26)
    except Exception:
        raise Denied(422,"Use one sheet without links or formulas.") from None
    h.check(len(rows)>1,"Include data rows.")
    header=rows.pop(0)
    if header[:len(ui.fields(kind))]==ui.header(kind) and not any(header[len(ui.fields(kind)):]):
        return [dict(zip(ui.fields(kind),row),kind=kind) for row in rows]
    if header[0].casefold() in ("member name","name","member","borrower"):
        if kind=="contribution":
            totals={}
            for row in rows:
                if row[0].casefold() in ("total","totals","monthly total","monthly totals"):
                    totals={header[i]:v for i,v in enumerate(row) if i and v}
            result=[]
            for row in rows:
                if row[0].casefold() in ("total","totals","monthly total","monthly totals"):
                    continue
                for i,value in enumerate(row[1:],1):
                    if not value or "total" in header[i].casefold():
                        continue
                    result.append(dict(kind=kind,member="",remarks=row[0],months=header[i],day=value,
                                       monthly_total=totals.get(header[i],"")))
            h.check(all(any(x["months"]==m for x in result) or v=="0" for m,v in totals.items()),
                    "A monthly total has no supporting dates.")
            return result
        if kind in ("loan","repayment"):
            aliases={"loan date":"day","disbursement date":"day","return date":"return_date",
                     "loan amount":"amount","loan ref":"original" if kind=="repayment" else "source",
                     "interest amount":"agreed_interest" if kind=="loan" else "interest",
                     "interest rate":"interest_rate","repayment date":"day","repayment amount":"amount",
                     "principal repaid":"principal","interest received":"interest"}
            if kind=="loan":
                aliases.update({"repayment date":"paid_day","return date":"paid_day",
                                "repayment amount":"total_paid","total paid":"total_paid",
                                "repayment method":"paid_method","repayment reference":"paid_reference"})
            result=[]
            for row in rows:
                item=dict(kind=kind,member="",remarks=row[0])
                notes=[]
                for col,val in zip(header[1:],row[1:]):
                    if not val:
                        continue
                    key=aliases.get(col.casefold(),col.casefold().replace(" ","_"))
                    if key in fields and key not in item:
                        item[key]=val
                    else:
                        notes.append(f"{col}: {val}")
                if notes:
                    item["evidence"]=" / ".join(notes)
                result.append(item)
            return result
    h.check(header[:len(fields)]==fields and not any(header[len(fields):]),"Use the unchanged template header.")
    return [dict(zip(fields,row),kind=kind) for row in rows]


def install(api,workbook,officer,download):
    history_evidence.install(api,officer)

    async def draft(request:Request):
        return await payload(request,Draft)

    async def confirmation(request:Request):
        return await payload(request,Confirm,sensitive=True)

    def preview(request,rows):
        try:
            with db_for(request) as db:
                user=officer(request,db)
                bid=h.stage(db,user,rows)
                return {"next":f"/records?batch={bid}"}
        except IntegrityError:
            raise Denied(409,"Draft already exists. Review your imports.") from None

    @api.post("/records/membership")
    async def membership(request:Request):
        data=await payload(request,Membership)
        try:
            with db_for(request) as db:
                lock(db)
                user=officer(request,db)
                bid=h.save_membership(db,user,data.member,data.day,data.status,data.previous)
        except IntegrityError:
            raise Denied(409,"Membership changed. Refresh the member before saving.") from None
        return {"next":f"/records?tab=membership&uid={data.member}&saved={bid}"}

    @api.post("/records/loan")
    def save_loan(request:Request,data=Depends(draft)):
        h.check(data.currency=="INR" and len(data.rows)==1 and data.rows[0].get("kind")=="loan"
                and not set(data.rows[0]).intersection((*h.LOAN_PAYMENT,"calculation","agreed_interest")),
                "Save one loan at a time. Record receipts in Repayments.")
        try:
            with db_for(request) as db:
                lock(db)
                user=officer(request,db)
                bid=h.stage(db,user,ui.normalize(data.rows,inr=True))
                batch,content=h.review(db,user,bid)
                if content["preview"]["errors"]:
                    raise Denied(422,content["preview"]["errors"][0])
                h.confirm(db,user,bid,batch.digest)
        except IntegrityError:
            raise Denied(409,"Duplicate loan. Check saved records.") from None
        return {"next":f"/records?tab=loan&saved={bid}"}

    @api.post("/records/preview")
    def manual(request:Request,data=Depends(draft)):
        return preview(request,ui.normalize(data.rows,inr=data.currency=="INR" or not all("source" in r for r in data.rows)))

    @api.post("/records/import/{kind}")
    def upload(request:Request,kind:str,raw=Depends(workbook)):
        with db_for(request) as db:
            user=officer(request,db)
            rows=spreadsheet(raw,kind)
            bid=h.stage(db,user,ui.normalize(rows,inr=not all("source" in r for r in rows)))
            return {"next":f"/records?batch={bid}"}

    @api.post("/records/confirm")
    def confirm(request:Request,data=Depends(confirmation)):
        try:
            with db_for(request) as db:
                lock(db)
                user=officer(request,db)
                # Decide from the locked, authenticated draft, including mixed imports.
                _,draft=h.review(db,user,data.uid)
                if any(row["kind"]=="reverse" for row in draft["history"]):
                    reauthenticate(request,db,user)
                posted=h.confirm(db,user,data.uid,data.digest)
        except IntegrityError:
            raise Denied(409,"Duplicate posting. Review the history.") from None
        if len(posted)==1 and posted[0]["kind"]=="contribution":
            row=posted[0]
            return {"next":f"/records?tab=contribution&uid={row['member']}&year={row['months'][:4]}&saved={data.uid}"}
        if len(posted)==1 and posted[0]["kind"]=="membership":
            return {"next":f"/records?tab=membership&uid={posted[0]['member']}&saved={data.uid}"}
        return {"next":f"/records?tab=audit&saved={data.uid}"}

    @api.get("/records/template/{kind}")
    def template(request:Request,kind:str):
        with db_for(request) as db:
            officer(request,db)
            h.check(kind in h.FIELDS,"Unknown template.")
            return download(documents.excel([ui.header(kind)]),f"TeamFund-{kind}.xlsx")

    @api.get("/records/export/{fmt}")
    def export(request:Request,fmt:Literal["xlsx","pdf"]):
        with db_for(request) as db:
            user=officer(request,db)
            rows=h.filtered(h.active(h.records(db,user,True)),request.query_params)
            keys="kind day member amount method journal donor purpose category principal interest months".split()
            table=[[ui.LABELS[k]+(" (INR)" if k in ui.AMOUNTS else "") for k in keys]]
            for r in rows:
                table.append([ui.rupees(r[k]) if k in ui.AMOUNTS and r.get(k) not in (None,"") else
                              ui.display(k,r[k]) if r.get(k) else "" for k in keys])
            raw=documents.excel(table) if fmt=="xlsx" else documents.pdf("History / INR",table)
            h.auth.audit(db,"history.export",user,user.id)
            return download(raw,"TeamFund-history."+fmt)
