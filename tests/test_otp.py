from datetime import timedelta
import secrets
import ssl
from unittest.mock import MagicMock

from sqlalchemy import select
from app.db.engine import transaction
from app.modules.identity import service,mail
from app.modules.identity.auth_models import Token
from app.modules.identity.models import User
from test_identity import api,client,identity,post


def test_attempts_binding_cooldown_and_single_use(api,monkeypatch):
    c=client(api)
    data=identity(7)
    email=data["email"]
    start=service.now()
    monkeypatch.setattr(service,"now",lambda:start)
    assert post(c,"register",data).status_code==202
    code,expires=api.state.mail[-1][2:]
    assert len(code)==6 and code.isascii() and code.isdigit()
    assert expires==start+timedelta(minutes=5)
    page=c.get("/verify")
    assert "inputmode=\"numeric\"" in page.text and "id=\"resend\"" in page.text
    assert post(c,"verify",dict(email="other@example.test",token=code)).status_code==400
    assert post(c,"verify",dict(email=email,token="abcdef")).status_code==422
    assert post(c,"resend",dict(email=email)).status_code==429
    wrong=str((int(code)+1)%1000000).zfill(6)
    for _ in range(5):
        assert post(c,"verify",dict(email=email,token=wrong)).status_code==400
    assert post(c,"verify",dict(email=email,token=code)).status_code==400
    with transaction(api.state.engine) as db:
        assert db.scalar(select(User.state))==service.VERIFY
        assert db.scalar(select(Token).where(Token.purpose=="email-otp-v1")).consumed_at
    monkeypatch.setattr(service,"now",lambda:start+timedelta(seconds=60))
    assert post(c,"resend",dict(email=email)).status_code==202
    fresh=api.state.mail[-1][2]
    assert fresh!=code
    assert post(c,"verify",dict(email=email,token=code)).status_code==400
    assert post(c,"verify",dict(email=email,token=fresh)).status_code==200
    assert post(c,"verify",dict(email=email,token=fresh)).status_code==400
    with transaction(api.state.engine) as db:
        assert db.scalar(select(User.state))==service.PENDING


def test_otp_expiry_exact_boundary(api,monkeypatch):
    c=client(api)
    data=identity(8)
    monkeypatch.setattr(service.secrets,"randbelow",lambda n:123)
    post(c,"register",data)
    code,expiry=api.state.mail[-1][2:]
    assert code.startswith("000")
    monkeypatch.setattr(service,"now",lambda:expiry)
    assert post(c,"verify",dict(email=data["email"],token=code)).status_code==400


def test_brevo_rejection_no_fallback(api,monkeypatch,caplog):
    c=client(api)
    data=identity(12)
    key=secrets.token_urlsafe()
    monkeypatch.setenv("TEAMFUND_MAIL","brevo")
    monkeypatch.setenv("APP_ENV","test")
    monkeypatch.setattr(mail,"credentials",lambda:("sender@example.test",key))
    http=MagicMock()
    monkeypatch.setattr(mail,"HTTPSConnection",http)
    inbox=MagicMock()
    monkeypatch.setattr(mail,"inbox",inbox)
    reply=http.return_value.getresponse.return_value
    reply.status=401
    reply.read.return_value=('{"code":"unauthorized","message":"'+key+'"}').encode()
    api.state.send_mail=mail.deliver
    response=post(c,"register",data)
    assert response.status_code==503 and key not in response.text+caplog.text
    assert not inbox.called and "unauthorized" in caplog.text
    assert http.call_args.args==("api.brevo.com",443)
    ctx=http.call_args.kwargs["context"]
    assert ctx.verify_mode==ssl.CERT_REQUIRED and ctx.check_hostname
    with transaction(api.state.engine) as db:
        assert db.scalar(select(Token)).consumed_at
        assert db.scalar(select(User.state))==service.VERIFY


def test_https_required(monkeypatch):
    monkeypatch.setenv("TEAMFUND_MAIL","brevo")
    monkeypatch.setenv("APP_ENV","test")
    monkeypatch.setattr(mail,"credentials",lambda:("sender@example.test",secrets.token_urlsafe()))
    http=MagicMock()
    monkeypatch.setattr(mail,"HTTPSConnection",http)
    http.return_value.request.side_effect=ssl.SSLCertVerificationError()
    import pytest
    with pytest.raises(RuntimeError):
        mail.deliver("recipient@example.test","verify","fixture",service.now())
    assert not http.return_value.getresponse.called
