import calendar
from typing import Literal, Annotated
from pydantic import BeforeValidator
from urllib.parse import urlencode

from fastapi import Depends, Path, Query, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select

from app.modules.identity import service as auth
from app.modules.identity.auth_models import Profile
from app.modules.identity.web import actor, db_for, page, payload
from app.modules.identity.security import Denied, now
from app.modules.contributions import service as fund
from . import service as people, overview, payments
from app.modules.identity.inputs import Input
from app.modules.identity.web import reauthenticate

from app.modules.finance import web as finance

from app.modules.operations import web as operations

PAGES = {"help":"Help & Queries", "queries":"Member Queries", "member":"Overview", "admin":"Administration", "members":"Members",
         "payments":"My Payments", "history":"My History", "register-year":"Annual Reports",
         "teampay":"TeamPay", "expenses":"Expenses", "ledger":"Fund Transactions", "loans":"Loans", "voting":"Voting", "profile":"My Profile", "notifications":"Notifications",
         "records":"Historical Records","donations":"Donations & Other Income","reports":"Reports","imports":"Import archive","privacy":"Privacy Settings", "contributions":"Monthly contributions"}


class TeamName(Input):
    name:str


def routes(app, api):
    from app.modules.finance import cash
    from . import queries
    queries.install(api)
    cash.install(app,api,PAGES)
    finance.routes(api)
    operations.routes(api)

    async def team_input(request:Request):
        return await payload(request,TeamName,sensitive=True)

    @api.post("/team-name")
    def team_name(request:Request,data=Depends(team_input)):
        with db_for(request) as db:
            finance.ledger.lock(db)
            user=operations.officer(request,db)
            reauthenticate(request,db,user)
            overview.rename(db,user,data.name)
        return {"next":"/admin"}

    def statement_owner(db,user,person_id):
        if not person_id:
            return user
        operations.history.primary(db,user)
        owner=db.scalar(select(fund.User).where(fund.User.id==person_id,
            fund.User.verified_at.is_not(None),fund.User.decided_at.is_not(None),
            fund.User.state.in_(("ACTIVE","SUSPENDED"))))
        if not owner:
            raise Denied(404,"Member unavailable.")
        return owner

    @api.get("/member/receipts/{number}")
    def member_receipt(request: Request, person_id:int=Query(0,ge=0,lt=2**63), number: int = Path(gt=0,lt=2**63)):
        with db_for(request) as db:
            user=actor(request,db)
            owner=statement_owner(db,user,person_id)
            items=payments.transactions(db,owner,fund.history(db,owner.id),
                operations.history.records(db,user,statement=True,subject=owner.id))
            tx=next((t for t in items if t.get("receipt")==number),None)
            if not tx:
                raise Denied(404,"Receipt unavailable.")
            lines=[f"TeamFund | {tx['key']} | {tx['status']}",tx["title"],
                   tx["day"].strftime("%d %B %Y"),fund.money(tx["amount"]),tx["method"]]
            if tx.get("ref"):
                lines.append(tx["ref"])
            for field,label in (("parts","Allocation"),("reserved","Reserved")):
                lines.extend(f"{label} {m:%B %Y} {fund.money(v)}" for m,v in tx[field].items())
            if "interest" in tx:
                lines.extend([f"Principal {fund.money(tx['principal'])}",f"Interest {fund.money(tx['interest'])}"])
            return Response(chr(10).join(lines),media_type="text/plain",headers={
                "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
                "Content-Disposition":f'attachment; filename="TF-{number}.txt"'})

    def screen(name):
        def render(request: Request, year: Annotated[int | None, Query(ge=2000, le=9999), BeforeValidator(lambda v: None if v=='' else v)] = None,
                   person_id:int=Query(0,ge=0,lt=2**63), pg: int = Query(1,ge=1,le=1000000), ay: Annotated[int | None, Query(ge=2025,le=9999), BeforeValidator(lambda v: None if v=='' else v)] = None,
                   q: str = Query("", max_length=191), scope: Literal["all","active","inactive"]="all",
                   batch: int = Query(0, ge=0, lt=2**63), period: int = Query(0, ge=0, le=12), method: str = Query("", max_length=64)):
            with db_for(request) as db:
                user = actor(request, db)
                slot = auth.slot_for(db, user.id)
                if db.info["primary_session"] and not db.info["workspace"]:
                    return RedirectResponse("/workspace",303)
                if name == "member" and slot:
                    return RedirectResponse("/admin", 303)
                manage = fund.MANAGE in auth.permissions(db, slot)
                if name == "contributions" and not (slot and slot.is_primary):
                    raise Denied()
                today = fund.month(now())
                year = year or today.year
                if name in ("payments","history","register-year") and year<2025:
                    raise Denied(422,"Select a reporting year from 2025 onward.")
                context = dict(workspace=True, labels=PAGES, user=user, slot=slot, manage=manage,
                               today=today, year=year, months=list(calendar.month_abbr)[1:],
                               money=fund.money, fields=people.FIELDS, q=q, scope=scope,
                               period=period, method=method)
                if name in ("queries","help"):
                    context.update(queries.inbox(db,user,name=="queries",request.query_params))
                if name in ("loans","voting","notifications") and hasattr(request.app.state,"loan_engine"):
                    with finance.loan_lab.workspace(request,db,user) as lab:
                        context.update(finance.context(lab,user,bool(slot and slot.is_primary),name))
                        if name=="notifications":
                            live=finance.context(db,user,bool(slot and slot.is_primary),name)
                            context["alerts"]+=live["alerts"]
                            context["messages"]+=live["messages"]
                            context["messages"].sort(key=lambda n:n["time"],reverse=True)
                else:
                    context.update(finance.context(db,user,bool(slot and slot.is_primary),name))
                    if name in ("admin","member") and hasattr(request.app.state,"loan_engine"):
                        with finance.loan_lab.workspace(request,db,user) as lab:
                            context["alerts"]=finance.reminders(lab,user.id)+context["alerts"]
                    if name=="ledger" and hasattr(request.app.state,"loan_engine"):
                        with finance.loan_lab.workspace(request,db,user) as lab:
                            journal=finance.Journal
                            context["test_cash"]=lab.scalars(select(journal).where(
                                journal.kind=="repay",journal.evidence.startswith("CASH:"))
                                .order_by(journal.id.desc())).all()
                            context["test_balance"]=finance.ledger.balances(lab)
                if name=="ledger":
                    from app.modules.finance.statement import presentation
                    context.update(presentation(db,user,context["lines"],request.query_params))
                if name=="loans" and not slot:
                    history=operations.history
                    originals=history.active(history.records(db,user))
                    context["archived_loans"]=[
                        (loan,history.loan_totals(originals,loan),
                         sorted((r for r in originals if r["kind"]=="repayment" and
                                 r["original"]==loan["source"]),key=lambda r:r["day"],reverse=True))
                        for loan in reversed(originals) if loan["kind"]=="loan"]
                    context["loan_date"]=lambda value: history.day(value).strftime("%d %b %Y") if value else "Not recorded"
                if name in ("records","donations","member","admin"):
                    context.update(operations.history.panel(db,user,context["officer"],name,batch,year,request.query_params))
                context.update(operations.context(db,user,context["officer"],name,batch))
                if name in ("teampay","admin") and not request.app.state.production:
                    context.update(cash.panel(db,user,slot,name))
                if name in ("admin","member"):
                    context["verified_credits"]=list(cash.advances.remaining_parts(db,None if context["officer"] else [user.id]))
                if name=="teampay" and not request.app.state.production:
                    context["cycle_info"]=payments.cycle_info(db,user,context)
                if name == "teampay":
                    context["policy"] = db.scalar(select(fund.Policy))
                if name in ("member","admin"):
                    team_data=overview.read(db,user)
                if name=="member":
                    context["overview"]=overview.dashboard(db,user,context["day"],request.query_params,team_data)
                if name == "admin":
                    context.update(auth.dashboard(db, user))
                    if slot.is_primary:
                        context["team_name"]=team_data[0]
                if name in ("members","privacy"):
                    context["directory"] = people.directory(db, user.id, q if name=="members" else "",
                                                             scope if name=="members" else "all")
                if name=="members" and slot:
                    context.update(auth.dashboard(db,user))
                if name == "privacy":
                    context["rules"] = people.preferences(db, user.id)
                if name == "profile":
                    context["joined"]=overview.joining_dates(db,user.id).get(user.id)
                    history=operations.history
                    periods=history.periods(history.records(db,user),user.id)
                    if periods:
                        context["membership_status"]="Non-active" if max(periods,key=lambda p:p["day"])["end"] else "Active"
                    context["profile"] = db.scalar(select(Profile).where(Profile.user_id == user.id))
                if name in ("admin","member","profile","payments","history","notifications"):
                    rows = fund.history(db,user.id)
                    outstanding = [r for r in rows if r["pending"]]
                    context.update(outstanding=outstanding, personal=fund.totals(rows))
                if name in ("payments","history","register-year"):
                    years=set(range(2025,today.year+1)) | {year}
                    if name=="register-year":
                        data=operations.reports.annual_grid(db,user,year,manage,context["officer"])
                        context.update(data)
                        years.update(key.year for _,key,_ in cash.advances.remaining_parts(
                            db,None if manage or context["officer"] else [user.id]))
                    else:
                        owner=statement_owner(db,user,person_id)
                        if context["officer"]:
                            context.update(person_id=person_id,owner=owner,
                                roster=db.execute(select(fund.User.id,fund.User.first,fund.User.last)
                                    .where(fund.User.state.in_(("ACTIVE","SUSPENDED")),
                                           fund.User.decided_at.is_not(None),fund.User.verified_at.is_not(None))
                                    .order_by(fund.User.first,fund.User.last,fund.User.id)).all())
                        if owner.id!=user.id:
                            rows=fund.history(db,owner.id)
                        originals=operations.history.records(db,user,statement=True,subject=owner.id)
                        items=payments.transactions(db,owner,rows,originals)
                        years.update(r["month"].year for r in rows)
                        years.update(t["day"].year for t in items)
                        years.update(m.year for t in items for m in (*t["parts"],*t["reserved"]))
                        if name=="history":
                            context.update(payments.timeline(items,request.query_params))
                            context["filters"]=urlencode({k:v for k,v in request.query_params.items()
                                                          if k in ("q","year","period","title","method","status","person_id")})
                            from app.modules.operations import history_display
                            context["ui"]=history_display
                            context["past"]=operations.history.summary(db,owner,operations.history.active(originals))
                        else:
                            data=operations.reports.annual_grid(db,owner,year,False,False,originals)
                            context.update(cards=payments.cards(items,data,owner.id,year),ay=ay,
                                advances=[t for t in items if t["advance"] and
                                (not ay or t["day"].year==ay) and (not period or t["day"].month==period)])
                    context["years"]=sorted((y for y in years if y>=2025),reverse=True)
                if name in ("admin","member"):
                    monthly = fund.overview(db,today.year)
                    # Use the anonymous historical summary only before live billing begins.
                    if today < operations.history.LIVE:
                        for month in range(1,today.month+1):
                            past=team_data[1].get(f"{today.year}-{month:02d}")
                            if past:
                                monthly[month-1]=dict(due=past["due"],paid=past["paid"],
                                                      pending=past["due"]-past["paid"])
                    context.update(monthly=monthly, annual=fund.totals(monthly), current=monthly[today.month-1])
                if name=="reports":
                    context.update(operations.reports.annual_grid(db,user,year,manage,context["officer"]))
                if name in ("contributions","payments","admin","member"):
                    context.update(policy=db.scalar(select(fund.Policy)),
                                   rates=db.scalars(select(fund.Rate).order_by(fund.Rate.effective_month)).all())
                if name=="contributions":
                    rates=context["rates"]
                    current=next((r for r in reversed(rates) if r.effective_month<=today),None)
                    context.update(display_rate=current or (rates[0] if rates else None),
                                   default_amount=fund.DEFAULT,
                                   earliest=max(fund.following(today),context["policy"].start)
                                   if context["policy"] else fund.following(today),
                                   receiver=finance.upi.receiver_view(db) if not request.app.state.production else None)
                return page(request, name, **context)
        app.add_api_route("/"+name, render, methods=["GET"], include_in_schema=False)

    for name in PAGES:
        screen(name)

    @app.get("/members/{uid}", include_in_schema=False)
    @api.get("/members/{uid}")
    def person(request: Request, uid: int = Path(ge=1,le=2**64-1)):
        with db_for(request) as db:
            user = actor(request, db)
            result = people.details(db,user.id,uid)
            if request.url.path.startswith("/api/"):
                return result
            slot = auth.slot_for(db,user.id)
            return page(request,"members",workspace=True,labels=PAGES,user=user,slot=slot,
                        manage=fund.MANAGE in auth.permissions(db,slot),person=result,fields=people.FIELDS,officer=bool(slot and slot.is_primary))

    @api.get("/members")
    def directory(request: Request, q: str = Query("",max_length=191), scope: Literal["all","active","inactive"]="all"):
        with db_for(request) as db:
            return people.directory(db,actor(request,db).id,q,scope)

    @api.get("/obligations")
    def obligations(request: Request):
        with db_for(request) as db:
            return fund.history(db,actor(request,db).id)

    def write(path, schema, operation, target):
        async def parse(request: Request):
            return await payload(request,schema,sensitive=operation is fund.configure)

        def save(request: Request, data=Depends(parse)):
            with db_for(request) as db:
                if operation is fund.configure:
                    finance.ledger.lock(db)
                user=actor(request,db)
                if operation is fund.configure:
                    from app.modules.identity.web import reauthenticate
                    reauthenticate(request,db,user)
                result = operation(db,user,data)
                return {"next": target} if target else result

        api.add_api_route("/"+path, save, methods=["POST"], name=path)

    write("me/profile",people.Edit,people.edit,"/profile")
    write("me/privacy",people.Sharing,people.share,"/privacy")
    write("contributions/approve",fund.Approval,fund.configure,"/contributions")
    write("rates",fund.Change,fund.configure,"/contributions")
    write("teampay/preview",fund.Selection,lambda db,user,data: fund.preview(db,user.id,data),None)
