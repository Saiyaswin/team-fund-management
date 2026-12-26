"""One dedicated scheduler process, independent of web workers."""
from datetime import datetime, time
from time import sleep
from sqlalchemy.exc import SQLAlchemyError

from app.db.engine import build_engine, transaction
from app.modules.contributions.service import IST, following, generate, month, now
from app.modules.operations.reminders import tick, Denied
from app.modules.finance.ledger import lock
from tools.local_profile import load_profile


def run():
    import os
    os.environ["TEAMFUND_MAIL"]="brevo"
    engine = build_engine(load_profile("development", "web"))
    while True:
        try:
            with transaction(engine) as db:
                lock(db)
                generate(db)
            tick(engine)
        except Denied:
            sleep(60)
            continue
        except SQLAlchemyError:
            print("Cycle unavailable. Retrying in one minute.", flush=True)
            sleep(60)
            continue
        at = now()
        boundary = datetime.combine(following(month(at)), time.min, tzinfo=IST)
        sleep(min(30, max(0, (boundary-at).total_seconds())))


if __name__ == "__main__":
    run()
