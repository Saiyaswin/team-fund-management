"""Transactional delivery via Brevo. The development inbox is opt-in."""
from http.client import HTTPSConnection
import json
import logging
import os
from pathlib import Path
import re
import secrets
import ssl

from app.modules.identity.security import now

HOST="api.brevo.com"
PATH="/v3/smtp/email"
logger=logging.getLogger("teamfund.mail")


def inbox():
    return Path(os.environ["LOCALAPPDATA"]) / "TeamFund" / "Mail"


def record(status, result, identifier=None):
    event=json.dumps(dict(at=now().isoformat(),provider="brevo",status=status,
                          result=result,message_id=identifier),separators=(",",":"))
    if os.name=="nt" and os.getenv("APP_ENV","development")=="development":
        try:
            path=inbox().parent/"brevo-events.jsonl"
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("a",encoding="utf8") as f:
                f.write(event+"\n")
        except (KeyError,OSError):
            logger.error("Brevo event file unavailable")
    logging.getLogger("uvicorn.error").log(logging.INFO if identifier else logging.ERROR,"%s",event)


def credentials():
    if os.getenv("APP_ENV")=="production":
        from deploy.runtime import secret
        return os.environ["BREVO_FROM"],secret("brevo_api_key")
    from tools.brevo_setup import credentials as local
    return local()


def send_brevo(email,subject,body):
    status=None
    try:
        sender,key=credentials()
        data=json.dumps({"sender":{"name":"TeamFund","email":sender},
                         "to":[{"email":email}],"subject":subject,"textContent":body}).encode()
        context=ssl.create_default_context()
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        client=HTTPSConnection(HOST,443,context=context,timeout=15)
        try:
            client.request("POST",PATH,body=data,headers={"api-key":key,"accept":"application/json",
                                                          "content-type":"application/json"})
            response=client.getresponse()
            status=response.status
            raw=response.read(65536)
        finally:
            client.close()
    except Exception as exc:
        record(status,type(exc).__name__)
        raise RuntimeError("Brevo transport unavailable") from None
    try:
        result=json.loads(raw)
        if not isinstance(result,dict):
            result={}
    except (UnicodeError,ValueError):
        result={}
    identifier=result.get("messageId")
    if (status==201 and isinstance(identifier,str) and
            re.fullmatch(r"[A-Za-z0-9_.@<>:+-]{1,255}",identifier) and
            key not in identifier and email.casefold() not in identifier.casefold()):
        record(status,"accepted",identifier)
        return identifier
    code=result.get("code")
    safe=("unauthorized","permission_denied","invalid_parameter","missing_parameter",
          "invalid_parameter_value","not_enough_credits","too_many_requests","unauthorized_ip",
          "account_under_validation","invalid_credentials","not_acceptable","document_not_found",
          "forbidden","duplicate_parameter","method_not_allowed","internal_error")
    record(status,code if code in safe else "unexpected_response")
    raise RuntimeError("Brevo delivery not confirmed")


def deliver(email, purpose, token, expires):
    mode=os.getenv("TEAMFUND_MAIL","disabled")
    if mode=="local" and os.getenv("APP_ENV","development") in ("development","test"):
        from tools.local_backup import protect
        path=inbox()
        path.mkdir(parents=True,exist_ok=True)
        data=dict(email=email,purpose=purpose,code=token,expires=expires.isoformat())
        with (path/(secrets.token_hex(16)+".msg")).open("xb") as output:
            output.write(protect(json.dumps(data).encode()))
        return
    if mode!="brevo":
        raise RuntimeError("Mail unavailable")
    if purpose=="verify":
        subject="Verify your TeamFund email"
        body=(f"Your TeamFund verification code is {token}.\n\n"
              "It expires in 5 minutes. Do not share it. If you did not register, ignore this email.")
    elif purpose=="reset":
        subject="Reset your TeamFund password"
        body=f"Your single-use reset code is {token}. It expires in 15 minutes. Do not share it."
    elif purpose=="notification":
        subject="TeamFund | Update"
        body=token
    else:
        raise ValueError("Unknown mail purpose")
    return send_brevo(email,subject,body)


def read_local():
    from tools.local_backup import protect
    from datetime import datetime
    for file in sorted(inbox().glob("*.msg"), key=lambda p: p.stat().st_mtime, reverse=True):
        msg = json.loads(protect(file.read_bytes(), decrypt=True))
        if datetime.fromisoformat(msg["expires"]) > now():
            yield msg
        else:
            file.unlink()
