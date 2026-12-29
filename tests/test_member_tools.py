import pytest
from app.db.engine import transaction
from app.modules.members.service import preferences
from test_identity import api, client, identity, login, primary, post, verified
from test_workspace import write


@pytest.mark.parametrize("gender",[None,"Male","Female","Other","Prefer not to say"])
def test_private_profile(api,gender):
    admin,c=primary(api),client(api)
    data=identity(2)
    if gender:
        data["gender"]=gender
    uid=verified(api,c,data)
    assert post(admin,f"admin/{uid}/approve").status_code==200
    assert login(c,data).status_code==200
    with transaction(api.state.engine) as db:
        prefs=preferences(db,uid)
        for key,rule in prefs.items():
            private=key=="joined" or gender not in (None,"Male")
            assert rule["audience"]==("private" if private else "all")
    assert write(c,"me/profile",first="Test",last="Person",gender="Female").status_code==200
    assert "Female" in c.get("/profile").text
    assert "Female" not in admin.get(f"/members/{uid}").text
    assert write(c,"me/profile",first="Test",last="Person",gender="invalid").status_code==422
    with transaction(api.state.engine) as db:
        assert preferences(db,uid)==prefs
