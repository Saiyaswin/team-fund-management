from datetime import date
from fastapi import Depends, Request, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.modules.identity.web import actor, check_origin, db_for, payload, reauthenticate
from app.modules.identity.security import Denied
from . import ledger, upi, loans, inputs, loan_lab
from base64 import b64decode
from app.modules.identity.service import audit


async def pixels(request:Request,schema):
    check_origin(request)
    if request.headers.get("content-type")!="application/octet-stream":
        raise Denied(415,"Send a screenshot.")
    limit=upi.MAX_BYTES+8193
    size=request.headers.get("content-length","")
    if not size.isdigit() or len(size)>8 or int(size)>limit:
        raise Denied(413,"Screenshot too large.")
    request.app.state.security.limit("upi-upload",request.client.host,20,300)
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>limit:
            raise Denied(413,"Screenshot too large.")
        body.extend(chunk)
    end=body.find(b"\n",0,8193)
    if end<1:
        raise Denied(422,"Missing payment details.")
    try:
        return schema.model_validate_json(body[:end]),bytes(body[end+1:])
    except ValidationError:
        raise Denied(422,"Check the payment fields and selected months.") from None


async def proof(request:Request):
    return await pixels(request,upi.Claim)


async def transfer(request:Request):
    return await pixels(request,inputs.Transfer)


def install(api):
    @api.get("/sandbox/loans/{uid}/balance")
    def balance(request:Request,uid:int,day:date,response:Response):
        with loan_lab.session(request) as (db,user):
            if not db.info.get("loan_lab") or not 0<uid<2**63:
                raise Denied()
            origin=db.scalar(select(upi.Journal).where(upi.Journal.loan==uid,
                upi.Journal.kind=="disburse",upi.Journal.member==user.id))
            if not origin:
                raise Denied()
            ledger.require(origin.business_date<=day and day.year<9999)
            principal,interest=loans.outstanding(db,user.id,uid,day)
            elapsed=(day-origin.business_date).days
            poll=db.get(loans.Request,uid)
            quote=loans.early_quote(db,poll,origin.business_date,day)
            response.headers["Cache-Control"]="private, no-store"
            return dict(principal=str(principal),interest=str(interest),elapsed=elapsed,
                        chargeable=elapsed+quote["extra_days"],estimate=day!=ledger.today(),
                        payoff_interest=str(interest+loans.extra_interest(quote,principal)),**quote)

    @api.post("/sandbox/loans/disburse")
    def disburse(request:Request,args=Depends(transfer)):
        data,raw=args
        try:
            with loan_lab.session(request) as (db,user):
                slot=upi.slot_for(db,user.id)
                if not slot or not loans.policy(db):
                    raise Denied()
                image=None
                if raw or data.width or data.height:
                    image=upi.seal(db,upi.png(data.width,data.height,raw))
                loans.run(db,user,"disburse",data,True,proof=image)
                audit(db,"loan.manual_disbursement",user,user.id)
        except IntegrityError:
            raise Denied(409,"Transfer already recorded.") from None
        return {"next":"/loans"}

    @api.get("/sandbox/loans/{uid}/proof")
    def transfer_proof(request:Request,uid:int):
        with loan_lab.session(request) as (db,user):
            slot=upi.slot_for(db,user.id)
            if not slot:
                raise Denied()
            row=db.get(upi.Journal,uid)
            if not row or row.kind!="disburse" or not row.details.get("proof"):
                raise Denied(404,"Proof unavailable.")
            return Response(upi.seal(db,b64decode(row.details["proof"]),True),media_type="image/png",
                            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

    def register(action,schema,operation):
        async def parse(request:Request):
            return (await payload(request,schema,sensitive=action=="configure"),)

        def save(request:Request,args=Depends(parse if schema else proof)):
            try:
                if action.startswith("loans/"):
                    with loan_lab.session(request) as (db,user):
                        if not db.info.get("loan_lab"):
                            raise Denied()
                        operation(db,user,*args)
                        db.flush()
                    return {"next":"/loans"}
                with db_for(request) as db:
                    ledger.lock(db)
                    user=actor(request,db)
                    if action=="configure":
                        reauthenticate(request,db,user)
                    operation(db,user,*args)
                    db.flush()
            except IntegrityError:
                raise Denied(409,"Payment conflict. Check TeamPay before retrying.") from None
            return {"next":"/teampay"}

        api.add_api_route("/sandbox/upi/"+action,save,methods=["POST"],name="upi_"+action)

    register("submit",None,upi.submit)
    register("configure",upi.Configure,upi.configure)
    register("approve",upi.Approval,upi.review)
    register("reject",upi.Rejection,upi.review)

    register("loans/submit",None,upi.submit)
    register("loans/approve",upi.Approval,upi.review)
    register("loans/reject",upi.Rejection,upi.review)

    @api.get("/sandbox/upi/loans/{uid}/screenshot")
    def loan_screenshot(request:Request,uid:int):
        with loan_lab.session(request) as (db,user):
            if not db.info.get("loan_lab"):
                raise Denied()
            return read_screenshot(db,user,uid)

    @api.get("/sandbox/upi/{uid}/screenshot")
    def screenshot(request:Request,uid:int):
        with db_for(request) as db:
            user=actor(request,db)
            return read_screenshot(db,user,uid)


def read_screenshot(db,user,uid):
    stmt=select(upi.Submission.screenshot).where(upi.Submission.id==uid)
    if not upi.slot_for(db,user.id):
        stmt=stmt.where(upi.Submission.member==user.id)
    image=db.scalar(stmt)
    if not image:
        raise Denied(404,"Screenshot unavailable.")
    return Response(upi.seal(db,image,True),media_type="image/png",
                    headers={"Cache-Control":"private, no-store",
                             "X-Content-Type-Options":"nosniff",
                             "Content-Disposition":'inline; filename="proof.png"'})
