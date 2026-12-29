from test_identity import api, client, primary, post, identity, verified, login, ACCESS, REFRESH
from test_workspace import pair, write
from test_finance import team, collect, send
from test_upi import CREDIT, APPROVE, PAYEE, PHOTO, upload


def switch(c,mode):
    return write(c,"workspace",mode=mode)


def test_workspace_switch_and_denials(api):
    p,c,uid=pair(api)
    assert c.get("/workspace").status_code==403 and switch(c,"admin").status_code==403
    old=p.cookies[ACCESS]
    assert "Switch Workspace" in p.get("/admin").text
    assert switch(p,"member").status_code==200
    replay=client(api)
    replay.cookies.set(ACCESS,old)
    assert replay.get("/api/v1/me").status_code==401
    assert p.get("/api/v1/me").json()["slot"] is None
    assert "Switch Workspace" in p.get("/member").text and "My Payments" in p.get("/payments").text
    for path in ("admin","cash","ledger","expenses","records","donations","contributions","imports",
                 "payments?person_id="+str(uid),"history?person_id="+str(uid),"api/v1/reports/ledger/pdf?year=2026"):
        assert p.get("/"+path).status_code==403,path
    assert post(p,f"admin/{uid}/suspend").status_code==403
    assert p.get("/api/v1/reports/register/xlsx?year=2026").status_code==200
    assert p.get("/api/v1/records/export/pdf").status_code==403
    assert post(p,"refresh").status_code==200 and p.get("/admin").status_code==403
    assert switch(p,"admin").status_code==200 and p.get("/admin").status_code==200
    assert post(p,f"admin/{uid}/appoint").status_code==200
    assert c.get("/api/v1/me").status_code==401
    assert post(p,"logout").status_code==200 and p.get("/workspace").status_code==303


def test_chooser_and_secondary(api):
    p=primary(api)
    data=identity(2)
    c=client(api)
    uid=verified(api,c,data)
    for action in ("approve","appoint"):
        assert post(p,f"admin/{uid}/{action}").status_code==200
    assert login(c,data).json()["next"]=="/member"
    assert c.get("/admin").status_code==200 and c.get("/workspace").status_code==403
    assert switch(c,"admin").status_code==403 and c.get("/payments?person_id=1").status_code==403
    key=p.test_key
    assert post(p,"logout").status_code==200
    result=post(p,"login",dict(email=identity(1)["email"],password=key))
    assert result.json()["next"]=="/workspace"
    assert "Choose your workspace" in p.get("/workspace").text
    assert p.get("/admin").headers["location"]=="/workspace"
    assert p.post("/api/v1/workspace",json={"mode":"admin"}).status_code==403
    assert switch(p,"member").status_code==200


def test_selected_payments_and_proof(api,team):
    p,c,uid,items=team
    send(p,"upi/configure",**PAYEE)
    assert upload(c,items).status_code==200
    send(p,"upi/approve",**APPROVE)
    url=f"/api/v1/member/receipts/1?person_id={uid}"
    assert p.get(url).status_code==200
    for path in ("payments","history"):
        view=p.get(f"/{path}?person_id={uid}").text
        assert CREDIT["utr"] in view and PHOTO in view
    assert p.get(PHOTO).status_code==200
    assert switch(p,"member").status_code==200
    assert p.get(PHOTO).status_code==404 and p.get(url).status_code==403
    assert CREDIT["utr"] not in p.get("/history").text


def test_fund_statement(api,team):
    p,c,uid,_=team
    collect(team)
    from app.db.engine import transaction
    from app.modules.finance import ledger
    with transaction(api.state.engine) as db:
        before=ledger.balances(db)
        assert before["cash"]==20000 and before["contributions"]==-20000
    html=p.get("/ledger?period=0&account=cash").text
    assert "Credit" in html and "Debit" in html and ledger.money(-20000) not in html
    with transaction(api.state.engine) as db:
        assert ledger.balances(db)==before
    assert html.count("<summary>TF-1</summary>")==1 and "Incoming" in html
    assert "No matching transactions" in p.get("/ledger?account=bank").text
    assert "VOUCHER" in p.get("/ledger?q=voucher").text
    assert c.get("/ledger").status_code==403
