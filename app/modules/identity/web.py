from pathlib import Path
import base64
import hmac
import json
from cryptography.fernet import Fernet, InvalidToken
import os
import logging
import secrets

from typing import Literal
from fastapi import APIRouter, BackgroundTasks, Request, Depends, Path as PathParam
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.db.engine import transaction
from . import inputs, service as auth
from .mail import deliver
from .security import Denied, Security, now

BASE = Path(__file__).resolve().parents[2]
templates = Jinja2Templates(directory=str(BASE / "templates"))
ACCESS, REFRESH, CSRF = "__Host-access", "__Host-refresh", "__Host-csrf"
COOKIE = dict(secure=True, httponly=True, samesite="strict", path="/")
SCHEMAS = {"register": inputs.Registration, "login": inputs.Login, "verify": inputs.Verification,
           "resend": inputs.Email, "forgot": inputs.Email, "reset": inputs.Reset,
           "refresh": inputs.Input, "logout": inputs.Input}
NOTICE = "If eligible, you will receive a code. Check your inbox."


def safe_send(sender, message):
    try:
        sender(*message)
    except Exception:
        logging.getLogger("teamfund").error("Account mail delivery failed")


def csrf(request):
    cookie = request.cookies.get(CSRF, "")
    security = request.app.state.security
    return cookie if security.valid_csrf(cookie, cookie) else security.csrf()


HINT = "__Host-verification"


def hint_cipher(request):
    key = hmac.digest(request.app.state.security.key,b"teamfund/verification-hint","sha256")
    return Fernet(base64.urlsafe_b64encode(key))


def page(request, name, **data):
    if name == "verify":
        data.update(email="",seconds=0,mail_failed=False)
        try:
            raw=hint_cipher(request).decrypt(request.cookies.get(HINT,"").encode(),ttl=900)
            email,deadline,failed=json.loads(raw)
            data.update(email=email,seconds=max(0,deadline-int(now().timestamp())),mail_failed=failed)
        except InvalidToken:
            pass
    if data.get("slot"):
        data["labels"]=dict(data["labels"],payments="Payments",history="History")
    if getattr(request.state,"can_switch",False) and data.get("slot"):
        data["labels"]={k:v for k,v in data["labels"].items() if "/"+k not in PERSONAL_ROUTES}
    nonce = csrf(request)
    response = templates.TemplateResponse(request=request, name="workspace.html" if "workspace" in data else "page.html",
                                          context={"page": name, "csrf": nonce, **data})
    response.set_cookie(CSRF, nonce, **COOKIE)
    return response


def error(request, status, message):
    return JSONResponse({"error": f"request_{status}", "message": message,
                         "request_id": request.state.request_id}, status_code=status)


def db_for(request):
    engine = request.app.state.engine
    if engine is None:
        raise Denied(503, "Database unavailable. Try again later.")
    return transaction(engine)


PERSONAL_ROUTES = {
    "/profile", "/privacy", "/voting", "/api/v1/me/profile", "/api/v1/me/privacy",
    "/api/v1/obligations", "/api/v1/teampay/preview",
    "/api/v1/sandbox/cash-submit", "/api/v1/sandbox/upi/submit",
    "/api/v1/sandbox/request", "/api/v1/sandbox/vote",
    "/api/v1/sandbox/loans/{uid}/balance", "/api/v1/sandbox/upi/loans/submit",
}


def actor(request, db):
    user,_=auth.authenticate(db, request.app.state.security, request.cookies.get(ACCESS))
    request.state.can_switch=db.info["primary_session"]
    if db.info["primary_session"] and db.info["workspace"] != "member":
        if request.scope["route"].path in PERSONAL_ROUTES:
            raise Denied(403, "Switch to Member workspace for personal actions.")
    return user


def check_origin(request: Request):
    # Only same-origin JSON requests with a signed double-submit value may write.
    origin = request.headers.get("origin")
    if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site") == "cross-site":
        raise Denied()
    if not request.app.state.security.valid_csrf(request.cookies.get(CSRF, ""),
                                                 request.headers.get("x-csrf-token", "")):
        raise Denied(403, "Reload this page and try again.")


def checked(request: Request):
    check_origin(request)
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise Denied(415, "Send JSON.")
    limit=128000 if request.url.path=="/api/v1/records/preview" else 8192
    if not request.headers.get("content-length", "").isdigit() or int(request.headers["content-length"]) > limit:
        raise Denied(413, "Request too large.")


async def sensitive_body(request):
    checked(request)
    try:
        body=await request.json()
    except (ValueError,UnicodeError):
        raise Denied(422) from None
    if not isinstance(body,dict):
        raise Denied(422)
    request.state.confirmed_change=body.pop("confirmed_change",None) is True
    request.state.reauth=body.pop("reauth",None)
    return body


def reauthenticate(request,db,user):
    seat=auth.slot_for(db,user.id)
    password=request.state.reauth
    request.state.reauth=None
    if not seat or not seat.is_primary or not request.state.confirmed_change or not isinstance(password,str):
        raise Denied(403,"Confirm the change with your current password.")
    request.app.state.security.limit("reauth",str(user.id),12,300)
    if not auth.password_ok(user.password_hash,password):
        raise Denied(403,"Could not confirm your identity.")


async def payload(request, schema, *, sensitive=False):
    checked(request)
    try:
        if sensitive:
            return schema.model_validate(await sensitive_body(request))
        return schema.model_validate_json(await request.body())
    except ValidationError as exc:
        field = exc.errors(include_input=False, include_context=False)[0]["loc"]
        label = str(field[0]).replace("_", " ") if field and field[0] in schema.model_fields else "form"
        raise Denied(422, f"Check the {label} and confirm your entries.") from None


def cookies(response, pair):
    if pair:
        response.set_cookie(ACCESS, pair[0], max_age=600, **COOKIE)
        response.set_cookie(REFRESH, pair[1], max_age=auth.SESSION_DAYS*86400, **COOKIE)
    else:
        for key in (ACCESS, REFRESH):
            response.delete_cookie(key, **COOKIE)


def install(app, *, enabled, sender=deliver, allowed_hosts=None, production=False):
    app.state.production = production
    app.state.security = Security()
    app.state.send_mail = sender
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts or ["127.0.0.1", "localhost", "testserver"])
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
    api = APIRouter(prefix="/api/v1", tags=["Identity"], include_in_schema=enabled)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        request.state.request_id = secrets.token_hex(12)
        if production and request.url.path.startswith("/api/v1/sandbox"):
            return error(request,404,"Unavailable.")
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        if not request.url.path.startswith("/docs"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; object-src 'none'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        return response

    @app.exception_handler(Denied)
    async def denied(request, exc):
        if request.method == "GET" and exc.status == 401 and not request.url.path.startswith("/api/"):
            if REFRESH in request.cookies:
                return page(request, "renew")
            return RedirectResponse("/login", 303)
        return error(request, exc.status, exc.message)

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        return error(request, 503, "Unable to complete this request. Please retry.")

    @app.get("/", include_in_schema=False)
    def home(request: Request):
        if REFRESH in request.cookies:
            return RedirectResponse("/member",303)
        return page(request, "home")

    def public(name):
        def view(request: Request):
            return page(request, name)
        app.add_api_route("/" + name, view, methods=["GET"], include_in_schema=False)

    for name in ("login", "register", "verify", "forgot", "reset", "pending"):
        public(name)

    from app.modules.members.web import routes
    routes(app, api)

    @app.get("/workspace",include_in_schema=False)
    def choose(request:Request):
        with db_for(request) as db:
            user=actor(request,db)
            if not db.info["primary_session"]:
                raise Denied()
            response=templates.TemplateResponse(request=request,name="choose.html",
                        context=dict(user=user,csrf=csrf(request)))
            response.set_cookie(CSRF,response.context["csrf"],**COOKIE)
            return response

    class Choice(inputs.Input):
        mode:Literal["admin","member"]

    async def choice(request:Request):
        return await payload(request,Choice)

    @api.post("/workspace")
    def switch(request:Request,data=Depends(choice)):
        security=request.app.state.security
        with db_for(request) as db:
            user,row=auth.authenticate(db,security,request.cookies.get(ACCESS))
            if not db.info["primary_session"]:
                raise Denied()
            db.info["workspace"]=data.mode
            pair=auth.renew(db,security,user,row)
            auth.audit(db,"workspace."+data.mode,user,user.id)
        response=JSONResponse({"next":"/"+data.mode})
        cookies(response,pair)
        response.set_cookie(CSRF,security.csrf(),**COOKIE)
        return response

    @api.get("/me")
    def me(request: Request):
        with db_for(request) as db:
            user = actor(request, db)
            slot = auth.slot_for(db, user.id)
            return {"id": user.id, "first": user.first, "slot": slot.slot if slot else None,
                    "permissions": sorted(auth.permissions(db, slot))}

    def endpoint(action):
        async def parse(request: Request):
            return await payload(request, SCHEMAS[action])

        def run(request: Request, tasks: BackgroundTasks, data=Depends(parse)):
            if production and action in ("register","resend","forgot") and os.getenv("TEAMFUND_MAIL")!="brevo":
                raise Denied(503,"Mail service is disabled.")
            security = request.app.state.security
            client = request.client.host if request.client else "unknown"
            security.limit("ip:" + action, client, 60, 300)
            if hasattr(data, "email"):
                security.limit(action, data.email, 3 if action in ("resend", "forgot") else 15 if action=="verify" else 7)
            pair = message = target = None
            invalid_otp = False
            status, note = 200, ""
            try:
                with db_for(request) as db:
                    if action == "register":
                        message = auth.register(db, data)
                        target, status, note = "/verify", 202, NOTICE
                    elif action in ("forgot", "resend"):
                        message = auth.request_code(db, data.email, "verify" if action == "resend" else "reset")
                        target, status, note = ("/reset" if action == "forgot" else None), 202, NOTICE
                    elif action=="verify":
                        invalid_otp = not auth.verify_email(db,data)
                        target = "/pending"
                    elif action=="reset":
                        auth.consume(db, data, action)
                        target = "/login"
                    elif action == "login":
                        pair = auth.login(db, security, data)
                        target = ("/workspace" if db.info.get("choose_workspace") else "/member") if pair else "/pending"
                    elif action in ("logout", "refresh"):
                        user, row = auth.authenticate(db, security, request.cookies.get(REFRESH), "refresh")
                        if action == "logout":
                            row.revoked_at = now()
                            auth.audit(db, "logout", user, user.id)
                            target = "/login"
                        else:
                            pair = auth.renew(db,security,user,row)
                            target = "/member"
            except IntegrityError as exc:
                if action != "register" or exc.orig.args[0] != 1062:
                    raise
                target, status, note = "/verify", 202, NOTICE
            if invalid_otp:
                raise Denied(400,"Invalid or expired code. Check the email and use your latest code.")
            verification=action in ("register","resend")
            deadline=int((message[3] if message else now()+auth.OTP_TTL).timestamp()) if verification else 0
            if message and verification:
                try:
                    request.app.state.send_mail(*message)
                except Exception as exc:
                    failure=exc.__cause__ or exc
                    logging.getLogger("teamfund").error(
                        "Verification mail failed: %s TLS=%s",
                        type(failure).__name__,
                        getattr(failure,"verify_code",None))
                    with db_for(request) as db:
                        auth.cancel_verification(db,message)
                    status,note=503,"Email delivery failed. Request a new code after the cooldown."
            elif message:
                tasks.add_task(safe_send,request.app.state.send_mail,message)
            response = JSONResponse({"message": note, "next": target}, status_code=status)
            if verification:
                hint=hint_cipher(request).encrypt(json.dumps([data.email,deadline,status==503]).encode())
                response.set_cookie(HINT,hint.decode(),max_age=900,**COOKIE)
            if action=="verify":
                response.delete_cookie(HINT,**COOKIE)
            if action in ("login", "refresh", "logout", "reset"):
                cookies(response, pair)
                if action!="refresh":
                    response.set_cookie(CSRF, security.csrf(), **COOKIE)
            return response

        api.add_api_route("/auth/" + action, run, methods=["POST"], name=action,
                          openapi_extra={"requestBody": {"required": True, "content": {
                              "application/json": {"schema": SCHEMAS[action].model_json_schema()}}}})

    for action in SCHEMAS:
        endpoint(action)

    async def management_body(request:Request):
        if request.path_params["action"].startswith(("appoint_primary","grant_","remove_")):
            if await sensitive_body(request):
                raise Denied(422)
            return True
        return False

    @api.post("/admin/{uid}/{action}", dependencies=[Depends(checked)])
    def manage(request: Request, action: Literal["approve", "reject", "appoint_primary", "appoint", "revoke",
                                                  "suspend", "restore", "grant_suspend", "remove_suspend",
                                                  "grant_finance", "remove_finance"],
               uid: int = PathParam(ge=1, le=2**64-1), sensitive=Depends(management_body)):
        from app.modules.finance.ledger import lock
        with db_for(request) as db:
            lock(db)
            user=actor(request,db)
            if sensitive:
                reauthenticate(request,db,user)
            auth.administer(db,user,uid,action,confirmed=sensitive)
        return {"next": "/admin"}

    if production:
        api.routes[:] = [route for route in api.routes if not route.path.startswith("/api/v1/sandbox/")]
    app.include_router(api)
