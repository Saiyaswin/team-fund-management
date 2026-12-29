import os

import pytest
from tools import local_profile as lp


@pytest.fixture
def local(monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith("DB_") or key in {"APP_ENV", "DATABASE_URL", "LOCAL_TLS_EXCEPTION",
                                            "SYNTHETIC_DATA_ONLY"}:
            monkeypatch.delenv(key)
    monkeypatch.setattr(lp, "ROOT", tmp_path)
    monkeypatch.setattr(lp, "local_workstation", lambda: True)
    monkeypatch.setattr("app.core.config.local_workstation", lambda: True)
    monkeypatch.setattr(lp, "protect", lambda data, decrypt=False: data)
    return tmp_path


@pytest.mark.parametrize("env,role", lp.FILES)
def test_profile_separation(local, env, role):
    path = local / lp.FILES[env, role]
    path.write_text(lp.profile_text(env, role, "fake-test-only"))
    profile = lp.load_profile(env, role)
    assert profile.db_password.get_secret_value() == "fake-test-only"
    assert (profile.db_name, profile.db_user) == lp.TARGETS[env, role]
    assert not profile.local_tls_exception and profile.synthetic_data_only
    other = "web" if role == "migration" else "migration"
    (local / lp.FILES[env, other]).write_bytes(path.read_bytes())
    with pytest.raises(ValueError):
        lp.load_profile(env, other)


@pytest.mark.parametrize("key,value", [("APP_ENV","production"), ("APP_ENV","staging"),
                                      ("DB_USER","root"), ("DATABASE_URL","other")])
def test_no_overrides(local, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        lp.load_profile("development", "web")
