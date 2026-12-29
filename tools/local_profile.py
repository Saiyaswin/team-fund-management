"""Explicit, local-only profile loader. Never merge credentials between roles."""
import base64
import os
from pathlib import Path
import sys

from dotenv import dotenv_values

from app.core.config import Settings, TARGETS, local_workstation
from tools.local_backup import protect

FILES = {
    ("development", "web"): ".env",
    ("development", "migration"): ".env.migration",
    ("test", "web"): ".env.test",
    ("test", "migration"): ".env.test-migration",
}
ROOT = Path(__file__).resolve().parents[1]


def profile_text(env, role, password):
    schema, user = TARGETS[env, role]
    secret = base64.b64encode(protect(password.encode("utf-8"))).decode("ascii")
    return (f"APP_ENV={env}\nDB_ENABLED=true\nSYNTHETIC_DATA_ONLY=true\n"
            "LOCAL_TLS_EXCEPTION=false\nDB_HOST=127.0.0.1\nDB_PORT=3307\n"
            f"DB_NAME={schema}\nDB_USER={user}\nDB_PASSWORD_DPAPI={secret}\n")


def load_profile(env, role):
    if not local_workstation() or os.environ.get("APP_ENV", env) != env:
        raise ValueError("Unexpected deployment context")
    if any(k.startswith("DB_") or k in {"DATABASE_URL", "LOCAL_TLS_EXCEPTION",
                                        "SYNTHETIC_DATA_ONLY"} for k in os.environ):
        raise ValueError("Conflicting database environment overrides")
    path = ROOT / FILES[env, role]
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Invalid local credential path")
    fields = dotenv_values(path, interpolate=False)
    if set(fields) != {"APP_ENV", "DB_ENABLED", "DB_HOST", "DB_PORT", "DB_NAME",
                       "DB_USER", "SYNTHETIC_DATA_ONLY", "LOCAL_TLS_EXCEPTION",
                       "DB_PASSWORD_DPAPI"} or fields["APP_ENV"] != env:
        raise ValueError("Missing or mismatched profile")
    blob = base64.b64decode(fields.pop("DB_PASSWORD_DPAPI"), validate=True)
    settings = Settings(**{k.lower(): v for k, v in fields.items()},
                        db_password=protect(blob, decrypt=True).decode("utf-8"))
    settings.require_target(role)
    return settings


def load_upi_approval():
    """Only the loopback development launcher loads a receiver authorization."""
    from pathlib import Path
    if local_workstation() and os.environ.get("APP_ENV","development")=="development":
        path=Path(os.environ["LOCALAPPDATA"])/"TeamFund"/"direct-upi.sha256"
        if path.is_file() and not path.is_symlink():
            return path.read_text(encoding="ascii").strip()
    return None


def session_key():
    import secrets
    path=Path(os.environ["LOCALAPPDATA"])/"TeamFund"/"session-key.dpapi"
    if path.resolve()!=path:
        raise RuntimeError("Unexpected signing key location")
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        with path.open("xb") as stream:
            stream.write(protect(secrets.token_bytes(48)))
    key=protect(path.read_bytes(),decrypt=True)
    if len(key)!=48:
        raise RuntimeError("Invalid local session key")
    return key


def serve(*, local_inbox=False):
    import uvicorn
    settings = load_profile("development", "web")
    from app.factory import create_app

    from app.modules.identity import service
    from tools.brevo_setup import otp_key
    service.OTP_KEY=otp_key()
    os.environ["TEAMFUND_MAIL"]="local" if local_inbox else "brevo"
    from app.modules.finance import upi
    upi.APPROVED_RECEIVER=load_upi_approval()
    from app.modules.finance import loan_lab
    app=create_app(settings)
    app.state.security.key=session_key()
    path=Path(os.environ["LOCALAPPDATA"])/"TeamFund"/"loan-sandbox.sqlite3"
    if path.is_symlink():
        raise RuntimeError("Unexpected sandbox path")
    loan_lab.attach(app,path)
    uvicorn.run(app,
                host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    if sys.argv[1:] not in (["serve"],["serve","--local-inbox"]):
        raise SystemExit("Expected: python -m tools.local_profile serve")
    serve(local_inbox="--local-inbox" in sys.argv)
