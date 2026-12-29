"""Local synthetic pre-deployment checks. No live mail, payments or scheduling."""
import re

import pytest

from sqlalchemy import select, func
from app.db.engine import transaction
from app.modules.finance.models import Journal, Line
from app.modules.operations import documents, history
from app.modules.operations.models import Batch
from test_history import entries
from test_identity import api
from test_workspace import pair, write


@pytest.mark.parametrize("method,asset",[("CASH","cash"),("UPI","bank"),("BANK_TRANSFER","bank")])
def test_liquid_balance_once_per_receipt(api,method,asset):
    from app.modules.operations import reports
    _,_,uid=pair(api)
    rows=entries(uid)
    for row in rows:
        if "method" in row:
            row["method"]=method
    with transaction(api.state.engine) as db:
        admin=db.get(history.User,1)
        assert not any(history.ledger.balances(db).values())
        bid=history.stage(db,admin,rows)
        checksum=db.get(Batch,bid).digest
        history.confirm(db,admin,bid,checksum)
        with pytest.raises(history.Denied):
            history.confirm(db,admin,bid,checksum)
        # Cash flow in paise, with principal returned and actual interest counted once.
        liquid=30000-10000+6000+500+500+700-800
        balance=history.ledger.balances(db)
        assert balance[asset]==balance["cash"]+balance["bank"]==balance["available"]==liquid
        assert balance["principal"]==4000 and balance["interest"]==-500
        assert db.scalar(select(func.count()).select_from(Journal))==7
        assert reports.build(db,admin,True,True,"balance",2025,0)[-1][1]==liquid


def test_reconcile_originals_and_exports(api,monkeypatch):
    from datetime import datetime, UTC
    from app.modules.members import web
    monkeypatch.setattr(web,"now",lambda:datetime(2025,12,15,tzinfo=UTC))
    p,c,uid=pair(api)
    rows=entries(uid)
    rows[6]["method"]="BANK_TRANSFER"
    with transaction(api.state.engine) as db:
        admin=db.get(history.User,1)
        bid=history.stage(db,admin,rows)
        history.confirm(db,admin,bid,db.get(Batch,bid).digest)
        # Calculate from original receipts and outflows, independently of the reports.
        cash=30000-10000+5500+1000-800
        bank=500+700
        actual=history.ledger.balances(db)
        assert (actual["cash"],actual["bank"],actual["available"])==(cash,bank,cash+bank)
        assert (actual["donations"],actual["other_income"])==(-500,-700)
        assert (actual["principal"],actual["interest"],actual["expenses"])==(4000,-500,800)
        groups=db.execute(select(Journal.id,func.sum(Line.delta),func.count(Line.id))
                          .outerjoin(Line).group_by(Journal.id)).all()
        assert len(groups)==7  # The membership period has no financial posting.
        assert all(total==0 and n>=2 for _,total,n in groups)
    for viewer,page in ((p,"admin"),(c,"member")):
        tiles=viewer.get("/"+page).text.split('class="tiles">')[1].split("</div>")[0]
        assert tiles.count("<article")==14
        assert "Year collected</small><strong>₹300.00" in tiles
        assert "Year pending</small><strong>₹500.00" in tiles
        trend=viewer.get("/reports?year=2025").text
        assert 'data-paid="10000" data-pending="10000"' in trend
        assert all(x in tiles for x in ["₹257.00","₹12.00","₹269.00","₹5.00","₹7.00"])
    for kind,key,value in (("balance","Available","26900"),("income","Total","700"),("donations","Total","500")):
        path="/api/v1/reports/"+kind+"/"
        xlsx=documents.read_book(p.get(path+"xlsx?year=2025").content)
        assert any(r[0]==key and value in r for r in xlsx)
        pdf=p.get(path+"pdf?year=2025").content
        lines=[bytes.fromhex(s.decode()).decode("cp1252") for s in re.findall(rb"<([a-fA-F0-9]+)> Tj",pdf)]
        assert any(key in line and value in line for line in lines)


def test_query_input_and_throttling(api):
    p,c,_=pair(api)
    msg=dict(operation="new",category="Account",subject="O'Brien & <test>",message="Private")
    assert write(c,"help/conversation",**msg).status_code==200
    view=p.get("/queries",params={"q":"O'Brien"})
    assert view.status_code==200 and "&lt;test&gt;" in view.text
    for value in ("%", "_", "not a name' OR 'a'='a"):
        assert "No conversations found" in p.get("/queries",params={"q":value}).text
    for _ in range(29):
        assert write(c,"help/conversation",operation="read",thread=1,latest=1).status_code==200
    assert write(c,"help/conversation",**msg).status_code==429


def test_workspace_assets_and_role_forms(api):
    p,c,_=pair(api)
    assets=set()
    for viewer,route in ((p,"workspace"),(p,"admin"),(c,"profile"),(c,"help"),(p,"records"),(c,"login")):
        html=viewer.get("/"+route).text
        assets.update(re.findall(r'(?:src|href)="(/static/[^"]+)"',html))
    assert assets and all(c.get(url).status_code==200 for url in assets)
    assert "teampay/preview" not in p.get("/payments").text
    assert "teampay/preview" in c.get("/payments").text
    assert "upi/submit" not in p.get("/teampay").text
