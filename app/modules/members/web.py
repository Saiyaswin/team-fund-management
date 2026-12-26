import calendar
from typing import Literal

from fastapi import Depends, Path, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.modules.identity import service as auth
from app.modules.identity.auth_models import Profile
from app.modules.identity.web import actor, db_for, page, payload
from app.modules.identity.security import Denied, now
from app.modules.contributions import service as fund
from . import service as people

from app.modules.finance import web as finance

from app.modules.operations import web as operations

PAGES = {"member":"Overview", "admin":"Administration", "members":"Members",
         "payments":"My Payments", "history":"My History", "register-year":"Annual register",
         "teampay":"TeamPay", "expenses":"Expenses", "ledger":"Fund Transactions", "loans":"Loans", "voting":"Voting", "profile":"My Profile", "notifications":"Notifications",
         "reports":"Reports","imports":"Import archive","privacy":"Privacy Settings", "contributions":"Monthly contributions"}


def routes(app, api):
    from app.modules.finance import cash
    cash.install(app,api,PAGES)
    finance.routes(api)
    operations.routes(api)

    def screen(name):
        def render(request: Request, year: int | None = Query(None, ge=2000, le=9999),
                   q: str = Query("", max_length=191), scope: Literal["all","active","inactive"]="all",
                   batch: int = Query(0, ge=0, lt=2**63), period: int = Query(0, ge=0, le=12), method: str = Query("", max_length=64)):
            with db_for(request) as db:
                user = actor(request, db)
                slot = auth.slot_for(db, user.id)
                if name == "member" and slot:
                    return RedirectResponse("/admin", 303)
                manage = fund.MANAGE in auth.permissions(db, slot)
                if name == "contributions" and not (slot and slot.is_primary):
                    raise Denied()
                today = fund.month(now())
                year = year or today.year
                context = dict(workspace=True, labels=PAGES, user=user, slot=slot, manage=manage,
                               today=today, year=year, months=list(calendar.month_abbr)[1:],
                               money=fund.money, fields=people.FIELDS, q=q, scope=scope,
                               period=period, method=method)
                if name in ("loans","voting","notifications") and hasattr(request.app.state,"loan_engine"):
                    with finance.loan_lab.workspace(request,db,user) as lab:
                        context.update(finance.context(lab,user,bool(slot and slot.is_primary),name))
                        if name=="notifications":
                            context["alerts"]+=finance.context(db,user,bool(slot and slot.is_primary),name)["alerts"]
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
                context.update(operations.context(db,user,context["officer"],name,batch))
                if name in ("teampay","admin") and not request.app.state.production:
                    context.update(cash.panel(db,user,slot,name))
                if name in ("history","payments","admin","member"):
                    context["verified_credits"]=list(cash.advances.remaining_parts(db,[user.id]))
                if name == "teampay":
                    context["policy"] = db.scalar(select(fund.Policy))
                if name == "admin":
                    context.update(auth.dashboard(db, user))
                if name in ("members","privacy"):
                    context["directory"] = people.directory(db, user.id, q if name=="members" else "",
                                                             scope if name=="members" else "all")
                if name == "privacy":
                    context["rules"] = people.preferences(db, user.id)
                if name == "profile":
                    context["profile"] = db.scalar(select(Profile).where(Profile.user_id == user.id))
                if name in ("admin","member","profile","payments","history","notifications"):
                    rows = fund.history(db,user.id)
                    outstanding = [r for r in rows if r["pending"]]
                    context.update(outstanding=outstanding, personal=fund.totals(rows))
                    if name == "history":
                        current = [r for r in rows if r["month"].year == year]
                        receipts=cash.member_receipts(db,user.id,year,period,method)
                        context.update(cash_history=receipts,methods=sorted({e["method"] for r in current for e in r["events"]}|({"CASH"} if receipts else set())),
                                       records=[r for r in current if (not period or r["month"].month == period)
                                                and (not method or any(e["method"]==method for e in r["events"]))])
                if name in ("admin","member"):
                    monthly = fund.overview(db,today.year)
                    context.update(monthly=monthly, annual=fund.totals(monthly), current=monthly[today.month-1])
                if name in ("register-year","reports"):
                    context.update(fund.report(db,year,None if manage else user.id))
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
