"""One-time private operator command for an email-verified pending owner."""
from contextlib import contextmanager
from getpass import getpass
import sys
from types import SimpleNamespace

import pymysql
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.core.config import local_workstation
from app.db.engine import tls_context, transaction
from app.modules.identity.inputs import Email
from app.modules.identity.service import bootstrap


@contextmanager
def operator(password, schema):
    if not local_workstation() or schema not in ("teamfund_test", "teamfund_dev"):
        raise RuntimeError("Not the approved workstation or database")
    ctx = tls_context(SimpleNamespace(local_tls_exception=False))
    def connect():
        return pymysql.connect(host="127.0.0.1", port=3307, database=schema,
                               user="root", password=password, ssl=ctx, connect_timeout=5)
    engine = create_engine("mysql+pymysql://", creator=connect, poolclass=NullPool,
                           hide_parameters=True)
    try:
        with engine.connect() as conn:
            identity, db, port, version = conn.exec_driver_sql(
                "SELECT CURRENT_USER(), DATABASE(), @@port, VERSION()").one()
            if (db != schema or port != 3307 or version.split("-")[0] != "8.4.13"
                    or identity not in {"root@localhost", "root@127.0.0.1"}):
                raise RuntimeError("Unexpected operator context")
        yield engine
    finally:
        engine.dispose()


def main():
    if not sys.stdin.isatty():
        raise SystemExit("An interactive local console is required.")
    try:
        address = Email(email=getpass("Verified pending owner email (hidden): ")).email
        password = getpass("TeamFund password (hidden): ")
        with operator(getpass("MySQL administrator password (hidden): "), "teamfund_dev") as engine:
            with transaction(engine) as db:
                bootstrap(db, address, password)
    except Exception:
        raise SystemExit("No appointment confirmed. Check eligibility, credentials and slot availability.") from None
    print("Primary administrator created. Sign in through TeamFund.")


if __name__ == "__main__":
    main()
