"""Shared appearance, member scope and ordering on isolated records."""
from test_identity import api, client, primary, identity, verified, login, post
from test_workspace import pair, write
from test_finance import send
from test_advances import december


def test_themes_and_order(api,december):
    admin,member,uid,month,_=december
    for c,path in [(client(api),"/login"),(member,"/member"),(admin,"/admin")]:
        html=c.get(path).text
        assert 'data-dark' in html and '/static/divine.css' in html
        for label in ("Divine Ganesh","Hanuman Shakti","Royal Midnight"):
            assert label in html
    assert f'data-member="{uid}"' in member.get("/member").text
    assert 'data-member="1"' in admin.get("/admin").text
    from test_cash import voucher
    send(admin,"cash",**voucher(admin,1,"advance","200",parts={str(month):"200"}))
    html=admin.get("/admin").text
    sections=["Welcome,","Month collected","Contribution progress","Membership requests",
              "<h2>Administrators","Member access","Fund Transactions</a> ·","Record Cash Payment",
              "Pending Cash Payments","Cash to Bank Transfer","Verified advance credits"]
    positions=[html.index(label) for label in sections]
    assert positions==sorted(positions)
    assert "Verified advance credits" not in member.get("/member").text
    assert "Cash to Bank Transfer" not in member.get("/teampay").text


def test_verified_animation_requires_receipt(api,december):
    p,c,uid,month,_=december
    from app.modules.finance import ledger
    send(c,"cash-submit",kind="advance",day=str(ledger.today()),parts={str(month):"10"},amount="10",recipient=1)
    assert "data-verified-receipt" not in c.get("/teampay").text
    send(p,"cash-review",target=1,decision="approve",received="confirmed")
    assert 'data-verified-receipt="cash-' in c.get("/teampay").text
