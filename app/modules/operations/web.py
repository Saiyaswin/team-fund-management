from typing import Literal
from fastapi import Request, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from pydantic import Field
from app.modules.identity.inputs import Input
from app.modules.identity.web import actor,db_for,payload,check_origin,reauthenticate
from app.modules.identity import service as auth
from app.modules.identity.security import Denied
from app.modules.finance.ledger import lock
from app.modules.finance.web import primary
from app.modules.contributions.service import MANAGE
from . import reminders, reports, archive, documents, history
from .models import Batch,Delivery


class Confirmation(Input):
    uid:int=Field(gt=0,lt=2**63)
    digest:str=Field(pattern="^[a-f0-9]{64}$")
    confirm:Literal["archive"]


def officer(request,db):
    user=actor(request,db)
    if not primary(db,user):
        raise Denied()
    return user


def context(db,user,admin,name,batch):
    if name=="contributions":
        return dict(plan=reminders.latest(db),default_days=reminders.DAYS)
    if name=="imports":
        if not admin:
            raise Denied()
        selected=db.get(Batch,batch) if batch else None
        if selected and isinstance(archive.read(db,selected),dict):
            raise Denied(409,"Use Historical Records to review this draft.")
        return dict(batches=[b for b in db.scalars(select(Batch).order_by(Batch.id.desc())) if isinstance(archive.read(db,b),list)],
                    selected=selected,columns=archive.HEADER,preview=archive.read(db,selected) if selected else [])
    if name=="reports":
        return dict(reports=reports.available(admin))
    if name=="notifications":
        stmt=select(Delivery).order_by(Delivery.id.desc())
        if not admin:
            stmt=stmt.where(Delivery.recipient==user.id)
        return dict(plan=reminders.latest(db) if admin else None,default_days=reminders.DAYS,
                    deliveries=db.scalars(stmt.limit(200)).all())
    return {}


def download(raw,name):
    mime="application/pdf" if name.endswith(".pdf") else documents.MIME+"sheet"
    return Response(raw,media_type=mime,headers={"Content-Disposition":f'attachment; filename="{name}"'})


def routes(api):
    async def schedule(request:Request):
        return await payload(request,reminders.Schedule,sensitive=True)

    @api.post("/reminders")
    def configure(request:Request,data=Depends(schedule),source:Literal["notifications","contributions"]="notifications"):
        with db_for(request) as db:
            lock(db)
            user=officer(request,db)
            reauthenticate(request,db,user)
            reminders.configure(db,user,data)
        return {"next":"/"+source}

    @api.get("/reports/{kind}/{fmt}")
    def export(request:Request,kind:str,fmt:Literal["xlsx","pdf"],
               year:int=Query(ge=2000,le=9999),month:int=Query(1,ge=1,le=12)):
        with db_for(request) as db:
            user=actor(request,db)
            slot=auth.slot_for(db,user.id)
            admin=bool(slot and slot.is_primary)
            manage=MANAGE in auth.permissions(db,slot)
            rows=reports.build(db,user,admin,manage,kind,year,month)
            label=reports.available(admin)[kind]
            period=str(year)+(f"-{month:02d}" if kind=="monthly" else "")
            if kind in ("loans","borrowers","interest"):
                label+=" (Simulated)"
            sheet=label if kind in ("ledger","loans","borrowers","interest") else "TeamFund"
            data=documents.excel(rows,sheet_name=sheet) if fmt=="xlsx" else documents.pdf(f"{label} / {period} / paise",rows)
            auth.audit(db,"export."+kind+"."+fmt,user,user.id)
            filename="Fund-Transactions" if kind=="ledger" else kind
            return download(data,f"TeamFund-{filename}-{period}-paise.{fmt}")

    @api.get("/imports/template")
    def template(request:Request):
        with db_for(request) as db:
            officer(request,db)
            return download(documents.excel([archive.HEADER]),"TeamFund-template.xlsx")

    async def workbook(request:Request):
        check_origin(request)
        size=request.headers.get("content-length","")
        if not size.isdigit() or len(size)>6 or int(size)>512000:
            raise Denied(413,"Maximum workbook size is 512000 bytes.")
        if request.headers.get("content-type")!=documents.MIME+"sheet":
            raise Denied(415,"Select an XLSX workbook.")
        body=bytearray()
        async for part in request.stream():
            if len(body)+len(part)>512000:
                raise Denied(413,"Workbook too large.")
            body.extend(part)
        return bytes(body)

    from .history_web import install
    install(api,workbook,officer,download)

    @api.post("/imports/preview")
    def stage(request:Request,raw=Depends(workbook)):
        try:
            with db_for(request) as db:
                user=officer(request,db)
                batch=archive.stage(db,user,raw)
                auth.audit(db,"archive.preview",user,user.id)
                return {"next":f"/imports?batch={batch.id}"}
        except IntegrityError:
            raise Denied(409,"Already staged.") from None

    async def confirmation(request:Request):
        return await payload(request,Confirmation)

    @api.post("/imports/confirm")
    def confirm(request:Request,data=Depends(confirmation)):
        try:
            with db_for(request) as db:
                lock(db)
                user=officer(request,db)
                archive.confirm(db,user,data.uid,data.digest)
                auth.audit(db,"archive.confirm",user,user.id)
        except IntegrityError:
            raise Denied(409,"Duplicate historical record.") from None
        return {"next":f"/imports?batch={data.uid}"}
