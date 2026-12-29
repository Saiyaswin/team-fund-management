from datetime import date, datetime, timedelta, UTC
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.db.engine import transaction
from app.modules.identity.models import User
from app.modules.identity.security import Denied
from app.modules.members import service as people
from app.modules.contributions import service as fund
from test_identity import api, client, primary, post, login, verified, identity

BOUNDARY = datetime(2031,12,31,18,30,tzinfo=UTC)


def write(c, path, **data):
    if path.split("?")[0] in ("rates","reminders","contributions/approve","sandbox/loan_rate","sandbox/upi/configure"):
        data.setdefault("confirmed_change",True)
        data.setdefault("reauth",getattr(c,"test_key",""))
    return c.post("/api/v1/"+path,json=data,headers={"X-CSRF-Token":c.cookies["__Host-csrf"]})


def pair(api):
    p = primary(api)
    c = client(api)
    data = identity(2)
    uid = verified(api,c,data)
    assert post(p,f"admin/{uid}/approve").status_code==200
    assert login(c,data).status_code==200
    return p,c,uid


def test_workspace_pages(api):
    p,c,uid = pair(api)
    for path in "members members/1 profile privacy payments notifications loans voting history register-year".split():
        r = c.get("/"+path)
        assert r.status_code==200 and "viewport" in r.text
        assert client(api).get("/"+path).status_code==303
    assert c.get("/contributions").status_code==403
    assert p.get("/contributions").status_code==200
    assert "chart.js" in c.get("/member").text
    assert "Sign out" in p.get("/admin").text
    assert c.post("/api/v1/me/profile",json={}).status_code==403


def test_sharing_and_revocation(api):
    p,c,uid = pair(api)
    directory=p.get("/members").text
    assert identity(2)["mobile"] in directory
    assert all(label in directory for label in ("All Members","Active Members","Inactive Members"))
    assert write(c,"me/profile",first="Secretname",last="Person",address="<script>",age="").status_code==200
    assert "&lt;script&gt;" in c.get("/profile").text
    path = f"/api/v1/members/{uid}"
    assert c.get("/privacy").text.count('value="all" selected')==len(people.FIELDS)-1
    result=p.get(path).json()
    assert set(result)=={"id","name","email","mobile","shared"}
    assert set(result["shared"])==set(people.FIELDS)-{"contact","joined"}
    assert "Secretname" in p.get("/members").text
    assert p.get("/api/v1/members?q=Secretname").json()[0]["id"]==uid
    assert write(c,"me/privacy",field="contact",audience="selected",viewers=[uid]).status_code==422
    for audience,ids in [("selected",[1]),("all",[]),("private",[])]:
        assert write(c,"me/privacy",field="contact",audience=audience,viewers=ids).status_code==200
        assert ("Secretname" in p.get(path).text)==(audience!="private")
        assert ("Secretname" in p.get(f"/members/{uid}").text)==(audience!="private")
        assert "script&gt;" not in p.get(f"/members/{uid}").text
    assert not p.get("/api/v1/members?q=Secretname").json()
    assert identity(2)["mobile"] not in p.get("/members").text
    assert uid in {r["id"] for r in p.get("/api/v1/members?scope=active").json()}
    for field in people.FIELDS.keys()-{"contact"}:
        assert write(c,"me/privacy",field=field,audience="private").status_code==200
    for scope in ("active","inactive"):
        assert uid not in {r["id"] for r in p.get("/api/v1/members?scope="+scope).json()}
    assert p.get(path).json()["shared"]=={}
    assert c.get("/privacy").text.count('value="private" selected')==len(people.FIELDS)
    assert write(c,"me/privacy",field="password_hash",audience="all").status_code==422


def test_existing_preferences_and_viewer_eligibility(api):
    p,c,uid=pair(api)
    other=client(api)
    data=identity(3)
    viewer=verified(api,other,data)
    assert post(p,f"admin/{viewer}/approve").status_code==200
    assert login(other,data).status_code==200
    assert write(c,"me/privacy",field="total",audience="selected",viewers=[viewer]).status_code==200
    assert write(c,"me/privacy",field="pending",audience="private").status_code==200
    path=f"/api/v1/members/{uid}"
    assert "total" not in p.get(path).json()["shared"]
    assert "total" in other.get(path).json()["shared"]
    assert "pending" not in other.get(path).json()["shared"]
    assert c.get("/privacy").text.count('value="all" selected')==7
    with transaction(api.state.engine) as db:
        assert len(list(db.scalars(select(people.Rule))))==2
        u=db.get(User,viewer)
        for key,value in [("verified_at",None),("decided_at",None),("state","SUSPENDED")]:
            original=getattr(u,key)
            setattr(u,key,value)
            with pytest.raises(Denied):
                people.details(db,viewer,uid)
            assert not people.directory(db,uid,uid=viewer)
            with pytest.raises(Denied):
                people.share(db,db.get(User,uid),people.Sharing(field="contact",audience="selected",viewers=[viewer]))
            setattr(u,key,original)
    assert post(p,f"admin/{viewer}/suspend").status_code==200
    assert other.get(path).status_code==401


def test_policy_and_delegation(api):
    p,c,uid = pair(api)
    policy = dict(effective="2032-01",admins="exclude",joining="current",confirm="approve")
    assert write(c,"contributions/approve",**policy).status_code==403
    assert write(p,"contributions/approve",**policy).status_code==200
    assert write(p,"contributions/approve",**policy).status_code==409
    with transaction(api.state.engine) as db:
        assert fund.generate(db,BOUNDARY-timedelta(microseconds=1))==0
        assert fund.generate(db,BOUNDARY)==1
        assert fund.generate(db,BOUNDARY)==0
        assert fund.history(db,uid)[0]["due"]==20000
    assert post(p,f"admin/{uid}/appoint").status_code==200
    assert post(p,f"admin/{uid}/grant_finance").status_code==200
    assert write(p,"rates",effective="2001-01",rupees=1).status_code==422
    assert write(p,"rates",effective="2032-02",rupees=250).status_code==200
    assert write(p,"rates",effective="2032-02",rupees=225).status_code==200
    assert write(p,"rates",effective="2032-02",rupees=225).status_code==409


def test_activity_is_separate_from_access(api,monkeypatch):
    from app.modules.members import activity
    from app.modules.identity.service import slot_for
    p,c,uid=pair(api)
    with transaction(api.state.engine) as db:
        approved=db.get(User,uid).decided_at.astimezone(fund.IST).date()
        start=approved.replace(year=approved.year+1)
        db.get(User,1).decided_at=db.get(User,uid).decided_at
    day=start-timedelta(days=1)
    monkeypatch.setattr(activity,"today",lambda:day)
    def ids(scope):
        return {r["id"] for r in p.get("/api/v1/members?scope="+scope).json()}
    assert ids("active")=={1,uid}
    day=start
    assert ids("inactive")=={1,uid}
    assert c.get("/member").status_code==200 and p.get("/admin").status_code==200
    with transaction(api.state.engine) as db:
        assert slot_for(db,1).slot==1
        assert db.get(User,uid).state=="ACTIVE"
        at=datetime.combine(day,datetime.min.time(),tzinfo=fund.IST)
        key=day.replace(day=1)
        db.add(fund.Policy(start=key,admins_pay=True,join_month=True,approved_by=1,created_at=at))
        db.add(fund.Rate(effective_month=key,amount=20000,set_by=1,created_at=at))
        db.flush()
        fund.generate(db,at)
        obligation=fund.history(db,uid)[0]["id"]
        db.add(fund.Settlement(obligation_id=obligation,source="synthetic",amount=1,paid_at=at,method="cash"))
    assert ids("active")=={uid} and ids("inactive")=={1}
    assert write(c,"me/privacy",field="status",audience="private").status_code==200
    assert ids("active")==set() and ids("inactive")=={1} and ids("all")=={1,uid}


def seed(db):
    key=uuid4().hex
    u=User(first="Example",last="Fixture",email=key+"@example.test",mobile=key,state="ACTIVE",
           password_hash="disabled",created_at=BOUNDARY,verified_at=BOUNDARY,decided_at=BOUNDARY)
    db.add(u)
    db.flush()
    assert fund.generate(db,BOUNDARY)==0
    db.add(fund.Policy(start=date(2032,1,1),admins_pay=True,join_month=True,approved_by=u.id,created_at=BOUNDARY))
    for m in [1,2]:
        db.add(fund.Rate(effective_month=date(2032,m,1),amount=20000 if m==1 else 25000,
                         set_by=u.id,created_at=BOUNDARY))
    db.flush()
    assert fund.generate(db,BOUNDARY)>=1
    assert fund.generate(db,BOUNDARY)==0
    fund.generate(db,BOUNDARY+timedelta(days=32))
    return u


def test_balances_selection_and_isolation(api):
    with transaction(api.state.engine) as db:
        u=seed(db)
        rows=fund.history(db,u.id)
        assert [r["due"] for r in rows]==[20000,25000]
        ids=[r["id"] for r in rows]
        db.add(fund.Settlement(obligation_id=ids[0],source="a",amount=4500,paid_at=BOUNDARY,method="cash"))
        db.flush()
        assert fund.history(db,u.id)[0]["status"]=="Partially paid"
        assert fund.preview(db,u.id,fund.Selection(ids=ids))["amount"]==40500
        for viewer,items in [(u.id+1,ids),(u.id,ids*2)]:
            with pytest.raises(Denied):
                fund.preview(db,viewer,fund.Selection(ids=items))
        db.add(fund.Settlement(obligation_id=ids[0],source="b",amount=15500,paid_at=BOUNDARY,method="bank"))
        db.flush()
        assert fund.history(db,u.id)[0]["status"]=="Paid"
        assert fund.report(db,2032,u.id)["annual"]==dict(due=45000,paid=20000,pending=25000)
        assert fund.overview(db,2032)[0]["paid"]==20000
        people.share(db,u,people.Sharing(field="status",audience="all"))
        with pytest.raises(Denied):
            people.details(db,99,u.id)
        assert people.details(db,u.id,u.id)["shared"]["status"]==["Jan 2032 · Paid","Feb 2032 · Pending"]
        with pytest.raises(IntegrityError), db.begin_nested():
            db.add(fund.Obligation(member=u.id,cycle_id=db.scalar(select(fund.Cycle.id)),due=20000))
            db.flush()


def test_boundary_and_join_policy(api):
    assert fund.month(BOUNDARY-timedelta(seconds=1))==date(2031,12,1)
    assert fund.month(BOUNDARY)==date(2032,1,1)
    with transaction(api.state.engine) as db:
        u=seed(db)
        assert fund.generate(db,BOUNDARY,joining=u)==0
        assert fund.following(date(2032,2,1))==date(2032,3,1)


@pytest.mark.parametrize("joining",["current","next"])
def test_midmonth_approval_and_register(api,monkeypatch,joining):
    from app.modules.identity import service as identity_service
    p=primary(api)
    assert write(p,"contributions/approve",effective="2032-01",admins="include",
                 joining=joining,confirm="approve").status_code==200
    with transaction(api.state.engine) as db:
        assert fund.generate(db,BOUNDARY)==1
    c=client(api)
    data=identity(3)
    uid=verified(api,c,data)
    # Exercise the join hook directly with an approval timestamp in the cycle.
    with transaction(api.state.engine) as db:
        actor=db.get(User,1)
        monkeypatch.setattr(identity_service,"now",lambda:BOUNDARY+timedelta(days=3))
        identity_service.administer(db,actor,uid,"approve")
        assert len(fund.history(db,uid))==int(joining=="current")
        assert fund.generate(db,BOUNDARY+timedelta(days=32))==2
    monkeypatch.undo()
    assert login(c,data).status_code==200
    rows=c.get("/api/v1/obligations").json()
    assert len(rows)==1+int(joining=="current")
    result=write(c,"teampay/preview",ids=[r["id"] for r in rows]).json()
    assert result["amount"]==20000*len(rows) and not result["enabled"]
    assert write(p,"teampay/preview",ids=[rows[0]["id"]]).status_code==403
    assert write(p,"workspace",mode="member").status_code==200
    assert write(p,"teampay/preview",ids=[rows[0]["id"]]).status_code==409
    assert write(p,"workspace",mode="admin").status_code==200
    assert "<th>#1</th>" not in c.get("/register-year?year=2032").text
    assert f"<th>#{uid}</th>" in p.get("/register-year?year=2032").text
    assert "Pending" in c.get("/history?year=2032&period=2").text


def test_schema_preview_and_reverse():
    from alembic import command
    from alembic.config import Config
    from io import StringIO
    buf=StringIO()
    cfg=Config("alembic.ini",output_buffer=buf)
    command.upgrade(cfg,"0002:0003",sql=True)
    ddl=buf.getvalue()
    assert ddl.count("ENGINE=InnoDB")==7 and "DROP TABLE" not in ddl
    assert "UNIQUE (cycle_id, member)" in ddl.replace(chr(96),"")
    command.downgrade(cfg,"0003:0002",sql=True)
    assert buf.getvalue().count("DROP TABLE")==7


def test_register_grant_never_authorizes_rate_changes(api):
    p=primary(api)
    c=client(api)
    data=identity(7)
    uid=verified(api,c,data)
    for action in ("approve","appoint"):
        assert post(p,f"admin/{uid}/{action}").status_code==200
    assert login(c,data).status_code==200
    assert c.get("/contributions").status_code==403
    assert post(p,f"admin/{uid}/grant_finance").status_code==200
    assert login(c,data).status_code==200
    assert c.get("/contributions").status_code==403
    assert "Team annual register" in c.get("/register-year").text
    policy=dict(effective="2032-01",admins="exclude",joining="next",confirm="approve")
    assert write(c,"contributions/approve",**policy).status_code==403
    assert write(p,"contributions/approve",**policy).status_code==200
    assert write(c,"rates",effective="2032-02",rupees=225).status_code==403
    assert post(p,f"admin/{uid}/remove_finance").status_code==200
    assert login(c,data).status_code==200
    assert write(c,"rates",effective="2032-03",rupees=300).status_code==403
