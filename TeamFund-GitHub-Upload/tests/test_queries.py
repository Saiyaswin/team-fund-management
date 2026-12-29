from test_identity import api, client, identity, verified, login, post
from test_workspace import pair, write
from test_workspaces import switch


def test_private_queries(api):
    p,c,uid=pair(api)
    path="help/conversation"
    msg=dict(operation="new",category="Payment",subject="<b>private</b>",message="<script>secret</script>")
    assert c.get("/queries").status_code==403
    assert p.get("/help").status_code==403
    assert c.post("/api/v1/"+path,json=msg).status_code==403
    assert write(c,path,**dict(msg,message=" ")).status_code==422
    assert write(c,path,**dict(msg,message="a"*1501)).status_code==422
    assert write(c,path,**msg).status_code==200
    assert "1 unread" in p.get("/queries").text
    assert "&lt;script&gt;secret" in p.get("/queries?thread=1").text
    assert "private" not in p.get("/queries?category=Loan").text.split("Conversations</h2>")[-1]
    reply=dict(operation="reply",thread=1,latest=1,message="Checking")
    assert write(p,"queries/conversation",**reply).status_code==200
    assert write(p,"queries/conversation",**reply).status_code==409
    assert "1 unread" in c.get("/help").text
    assert write(c,path,operation="read",thread=1,latest=2).status_code==200
    assert "0 unread" in c.get("/help").text
    assert write(c,path,operation="resolve",thread=1,latest=2).status_code==403
    assert write(p,"queries/conversation",operation="resolve",thread=1,latest=2).status_code==200
    assert write(c,path,**dict(reply,latest=3)).status_code==409
    assert write(p,"queries/conversation",operation="reopen",thread=1,latest=3).status_code==200
    assert switch(p,"member").status_code==200
    assert p.get("/help?thread=1").status_code==404
    assert write(p,path,**reply).status_code==404
    assert p.get("/queries").status_code==403
    assert write(p,"queries/conversation",**reply).status_code==403


def test_admin_personal_boundaries(api):
    p,c,uid=pair(api)
    for route in ("profile","privacy","voting","api/v1/obligations"):
        assert p.get("/"+route).status_code==403
    assert write(p,"me/profile",first="Test",last="Person").status_code==403
    assert "cash-submit" not in p.get("/teampay").text
    assert "loan-request" not in p.get("/loans").text
    assert write(c,"help/conversation",operation="new",category="Account",subject="Access",message="Hello").status_code==200
    c=client(api)
    data=identity(3)
    uid=verified(api,c,data)
    assert post(p,f"admin/{uid}/approve").status_code==200
    assert post(p,f"admin/{uid}/appoint").status_code==200
    assert login(c,data).status_code==200
    for route in ("profile","teampay","loans","queries","help"):
        assert c.get("/"+route).status_code==200
    assert "1 unread" in c.get("/queries").text
    assert write(c,"queries/conversation",operation="read",thread=1,latest=1).status_code==200
    assert "0 unread" in c.get("/queries").text and "1 unread" in p.get("/queries").text
    assert write(c,"queries/conversation",operation="reply",thread=1,latest=1,message="Hello").status_code==200
    assert switch(p,"member").status_code==200
    assert p.get("/profile").status_code==200
