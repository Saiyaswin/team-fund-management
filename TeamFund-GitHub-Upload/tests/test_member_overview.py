from datetime import datetime, date, UTC, timedelta
from sqlalchemy import select

from app.db.engine import transaction
from app.modules.contributions import service as fund
from app.modules.identity.auth_models import LoginSession
from app.modules.identity.models import User
from app.modules.identity.security import now, Security
from app.modules.members import overview
from app.modules.operations import history
from app.modules.operations.models import Batch
from test_identity import api, client, primary, post, ACCESS, REFRESH
from test_workspace import pair, write, seed
from test_history import entries


def test_name_layout_and_directory(api):
    primary_client,c,uid=pair(api)
    params=dict(name="Our <Fund>",confirmed_change=True,reauth=primary_client.test_key)
    assert write(c,"team-name",**params).status_code==403
    assert write(primary_client,"team-name",name="Unsafe").status_code==403
    assert write(primary_client,"team-name",**dict(params,name="  ")).status_code==422
    assert write(primary_client,"team-name",**params).status_code==200
    html=c.get("/member").text
    labels=["Our &lt;Fund&gt;","Welcome, Test Person","Joining date not updated","Month collected",
            "Year collected","Month pending","Year pending","Interest received","Outstanding principal",
            "Pending interest","Cash in hand","Bank balance","Reserved advances","Available balance",
            "Contribution Progress","Monthly Contribution Performance","Monthly Contribution Champions"]
    assert [html.index(s) for s in labels]==sorted(html.index(s) for s in labels)
    assert html.count("<article>")==11
    assert html.count('<article class="income-card')==3 and 'income-summary' not in html
    assert html.index("Reserved advances")<html.index("Total Donations")<html.index("Other Income")<html.index("Combined Additional Income")<html.index("Available balance")
    assert "Verified advance credits" not in html and "My membership history" not in html
    assert "Be among the first contributors this month!" in html
    with transaction(api.state.engine) as db:
        user=db.get(User,1)
        a,b=entries(uid)[:2]
        period=dict(a,last="2025-10",end="2025-10-25")
        rejoin=dict(a,source="M2",day="2025-12-01",start="2025-12",rate="30000")
        batch_id=history.stage(db,user,[period,b,rejoin])
        history.confirm(db,user,batch_id,db.get(Batch,batch_id).digest)
        data=overview.dashboard(db,db.get(User,uid),date(2025,12,15),{"progress_month":"10"})
        assert data["annual"]["due"]==70000 and data["annual"]["paid"]==30000
        assert data["monthly"]["percent"]=="50.0"
        assert [x["full"] for x in data["bars"][8:]]==[1,0,0,0]
        assert [x["eligible"] for x in data["bars"][8:]]==[1,1,0,1]
        assert overview.champions(db,user,date(2025,9,30))==["Test Person"]
        assert overview.champions(db,user,date(2025,10,31))==[]
    assert "Member since: 02 September 2025" in c.get("/member").text
    assert "02 September 2025" not in primary_client.get("/members").text
    assert write(c,"me/privacy",field="joined",audience="selected",viewers=[1]).status_code==200
    assert "02 September 2025" in primary_client.get("/members").text
    assert write(c,"me/privacy",field="contact",audience="private").status_code==200
    assert "02 September 2025" not in primary_client.get("/members").text
    with transaction(api.state.engine) as db:
        assert overview.champions(db,db.get(User,1),date(2025,9,30))==[]


def test_settlements_and_advance_exclusion(api):
    with transaction(api.state.engine) as db:
        user=seed(db)
        day=date(2032,1,8)
        period=day.replace(day=1)
        rows=fund.history(db,user.id)
        instant=datetime(2032,1,4,10,15,tzinfo=UTC)
        for i,amount in enumerate((9000,11000)):
            db.add(fund.Settlement(obligation_id=rows[0]["id"],source=str(i),amount=amount,
                                   paid_at=instant+timedelta(hours=i),method="UPI"))
            db.flush()
            if not i:
                assert not overview.live_completions(db,period,day)
        assert overview.live_completions(db,period,day)[user.id][1]==instant+timedelta(hours=1)
        db.add(fund.Settlement(obligation_id=rows[1]["id"],source="advance",amount=25000,
                               paid_at=instant,method="Cash advance"))
        db.flush()
        assert not overview.live_completions(db,date(2032,2,1),date(2032,2,28))
        board=overview.dashboard(db,user,day,{})
        assert board["annual"]["due"]==20000
        assert board["bars"][0]["full"]==1 and board["bars"][1]["eligible"]==0


def test_ties_and_date_only_order():
    day=date(2027,1,2)
    t=datetime(2027,1,2,10,tzinfo=UTC)
    results={3:(day,t),1:(day,t+timedelta(hours=1)),2:(day,t)}
    assert overview.rank(results)==[2,3,1]
    results[3]=(day,None)
    assert overview.rank(results)==[1,2,3]


def test_persistent_login_rotation_and_restart(api):
    c=primary(api)
    old=dict(c.cookies)
    session_key=api.state.security.key
    with transaction(api.state.engine) as db:
        session=db.scalar(select(LoginSession))
        assert timedelta(days=29,hours=23)<session.expires_at-now()<=timedelta(days=30)
        session.expires_at=now()+timedelta(hours=1)
    api.state.security=Security()
    api.state.security.key=session_key
    c.cookies.delete(ACCESS)
    assert 'data-screen="renew"' in c.get("/member").text
    r=post(c,"refresh")
    assert r.status_code==200 and "Max-Age=2592000" in r.headers["set-cookie"]
    assert old[REFRESH]!=c.cookies[REFRESH]
    with transaction(api.state.engine) as db:
        active=db.scalars(select(LoginSession).where(LoginSession.revoked_at.is_(None))).all()
        assert len(active)==1 and active[0].expires_at>now()+timedelta(days=29)
    assert c.get("/api/v1/me").status_code==200
    replay=client(api)
    replay.cookies.update(old)
    assert post(replay,"refresh").status_code==401
    assert post(c,"logout").status_code==200
    assert not c.cookies.get(ACCESS) and not c.cookies.get(REFRESH)
    assert c.get("/api/v1/me").status_code==401
