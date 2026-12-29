"""Linux-only production entry point, independent of the Windows exception."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import ssl
import sys
import time

from sqlalchemy import create_engine, event, URL
from sqlalchemy.pool import NullPool
from app.db.engine import transaction

SECRETS=Path("/run/secrets")
ACCOUNTS={"web":"tf_web","scheduler":"tf_worker","migrate":"tf_migrator","bootstrap":"tf_bootstrap"}
PATCH="8.4.13.1"
REVISION="0014"


def require(ok):
    if not ok:
        raise RuntimeError("Deployment safety check failed")


def secret(name):
    value=(SECRETS/name).read_bytes().rstrip(b"\r\n")
    require(len(value)>=20 and b"\n" not in value and b"\0" not in value)
    return value.decode("ascii")


def flag(name):
    raw=os.getenv(name,"false")
    require(raw in ("true","false"))
    return raw=="true"


def guard():
    require(os.getenv("APP_ENV")=="production")
    require(not any(k.startswith("DB_") or k in {"DATABASE_URL","LOCAL_TLS_EXCEPTION",
                "SYNTHETIC_DATA_ONLY","LIVE_PAYMENTS_ENABLED","LIVE_LENDING_ENABLED",
                "SMTP_PASSWORD","BREVO_API_KEY","TEAMFUND_MAIL"} for k in os.environ))


def public_host():
    host=os.environ["PUBLIC_HOST"]
    require(len(host)<=253 and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",host)
            and not host.endswith(".invalid"))
    return host


def tls():
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.hostname_checks_common_name=False
    ctx.load_verify_locations(cafile=str(SECRETS/"db_ca"))
    return ctx


def verify(conn,user):
    with conn.cursor() as cursor:
        cursor.execute("SET SESSION time_zone='+00:00'")
        cursor.execute("SELECT CURRENT_USER(),DATABASE(),@@port,CURRENT_ROLE(),@@session.sql_mode,"
                       "@@session.time_zone,VERSION(),@@global.require_secure_transport")
        who,schema,port,roles,mode,zone,version,secure=cursor.fetchone()
        require((who,schema,port,roles,zone,version.split('-')[0],secure)==
                (user+"@%","teamfund",3306,"NONE","+00:00",PATCH,1))
        require("STRICT_TRANS_TABLES" in mode.split(","))
        cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_version'")
        require(cursor.fetchone()[1] in ("TLSv1.2","TLSv1.3"))


def database(role):
    guard()
    user=ACCOUNTS[role]
    url=URL.create("mysql+pymysql",username=user,password=secret("db_password"),
                   host="mysql",port=3306,database="teamfund")
    engine=create_engine(url,poolclass=NullPool,hide_parameters=True,
        connect_args=dict(ssl=tls(),charset="utf8mb4",local_infile=False,
                          connect_timeout=5,read_timeout=30,write_timeout=30))
    @event.listens_for(engine,"connect",insert=True)
    def check(connection,_):
        verify(connection,user)
    return engine


def check_schema(conn):
    require(conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()==REVISION)


def configure_mail():
    if flag("BREVO_ENABLED"):
        require(os.getenv("BREVO_FROM"))
        secret("brevo_api_key")
        os.environ["TEAMFUND_MAIL"]="brevo"
    else:
        os.environ["TEAMFUND_MAIL"]="disabled"


def routine_sql():
    """Rebuild the reviewed single-statement routines without global dump privileges."""
    from io import StringIO
    from alembic import command
    from alembic.config import Config
    buf=StringIO()
    command.upgrade(Config("alembic.ini",output_buffer=buf),"0009:"+REVISION,sql=True)
    routines=re.findall(r"^CREATE PROCEDURE (\w+)([^;]*;)",buf.getvalue(),re.M)
    require(len(routines)==10 and {name for name,_ in routines}==set(
        "history_people history_read history_append history_period cycle_eligible overview_read overview_name overview_publish overview_dates overview_champions".split()))
    return "\n".join("CREATE DEFINER='tf_migrator'@'%' PROCEDURE "+name+body for name,body in routines)


def web(engine):
    from app.factory import create_app
    from app.core.config import Settings
    from app.modules.identity.web import install
    from cryptography.fernet import Fernet
    host=public_host()
    key=bytes.fromhex(secret("session_key"))
    require(len(key)>=48)
    engine.history_evidence=Path("/var/lib/teamfund/evidence")
    engine.archive_cipher=Fernet(secret("archive_key").encode())
    configure_mail()
    app=create_app(Settings(app_env="production"),engine_factory=lambda:engine,
                   ready_check=check_schema)
    install(app,enabled=False,allowed_hosts=[host],production=True)
    import hmac
    from app.modules.identity import service
    service.OTP_KEY=hmac.digest(key,b"teamfund-email-otp-v1","sha256")
    app.state.security.key=key
    return app


def worker(engine):
    from apscheduler.schedulers.blocking import BlockingScheduler
    from app.modules.operations.reminders import tick
    from app.modules.contributions.service import generate
    from app.modules.identity.security import Denied
    require(flag("SCHEDULE_ENABLED") and flag("BREVO_ENABLED"))
    configure_mail()
    scheduler=BlockingScheduler(timezone="Asia/Kolkata")
    with engine.connect() as lease:
        check_schema(lease)
        require(lease.exec_driver_sql("SELECT GET_LOCK('teamfund.scheduler',0)").scalar_one()==1)
        def run():
            try:
                require(lease.exec_driver_sql("SELECT IS_USED_LOCK('teamfund.scheduler')=CONNECTION_ID()").scalar_one()==1)
                lease.commit()
                with transaction(engine) as db:
                    generate(db)
                try:
                    tick(engine)
                except Denied:
                    pass
                Path("/tmp/heartbeat").touch()
            except Exception:
                print("Scheduler failed safety or database checks",file=sys.stderr,flush=True)
                os._exit(1)
        scheduler.add_job(run,"cron",second="0,30",coalesce=True,max_instances=1,
                          next_run_time=datetime.now(timezone.utc),misfire_grace_time=60)
        scheduler.start()


def main(role):
    if role=="heartbeat":
        require(time.time()-Path("/tmp/heartbeat").stat().st_mtime<150)
        return
    if role=="routines":
        print(routine_sql())
        return
    engine=database(role)
    if role=="web":
        import uvicorn
        uvicorn.run(web(engine),host="0.0.0.0",port=8000,proxy_headers=True,
                    forwarded_allow_ips="172.30.86.2",access_log=False,server_header=False)
    elif role=="scheduler":
        worker(engine)
    elif role=="migrate":
        from alembic import command
        from alembic.config import Config
        cfg=Config("alembic.ini")
        cfg.attributes["deployment_engine"]=engine
        command.upgrade(cfg,REVISION)
    elif role=="bootstrap":
        from getpass import getpass
        from app.modules.identity.service import bootstrap
        from app.modules.identity.inputs import Email
        require(sys.stdin.isatty())
        email=Email(email=getpass("Verified owner email: ")).email
        password=getpass("Owner account password: ")
        with transaction(engine) as db:
            bootstrap(db,email,password)


if __name__=="__main__":
    try:
        main(sys.argv[1])
    except Exception:
        raise SystemExit("TeamFund stopped. Check release prerequisites and protected diagnostics.") from None
