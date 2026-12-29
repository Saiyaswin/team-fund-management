"""One engine per process role. No connection or DDL on import."""
import hashlib
import ssl
from contextlib import contextmanager

from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import CA_PATH, Settings

CA_SHA256 = "2d43f53d21a71460b396fdbf62c5f1ae11809aea6d9fca8a18023004fde66740"
LEAF_SHA256 = "5a16a0472ab1c872c27fa269e66a705971898422867e8ae2ab278ad5be7e5240"


class LocalTLS(ssl.SSLContext):
    def wrap_socket(self, sock, **kwargs):
        # PyMySQL calls this before transmitting the authentication response.
        peer = super().wrap_socket(sock, **kwargs)
        try:
            if peer.getpeername() != ("127.0.0.1", 3307):
                raise ssl.SSLCertVerificationError("Unexpected database peer")
            if hashlib.sha256(peer.getpeercert(binary_form=True)).hexdigest() != LEAF_SHA256:
                raise ssl.SSLCertVerificationError("MySQL certificate changed")
            return peer
        except Exception:
            peer.close()
            raise


def tls_context(settings: Settings) -> ssl.SSLContext:
    pem = CA_PATH.read_text(encoding="ascii")
    der = ssl.PEM_cert_to_DER_cert(pem)
    if pem.count("-----BEGIN") != 1 or hashlib.sha256(der).hexdigest() != CA_SHA256:
        raise ssl.SSLCertVerificationError("Unexpected MySQL trust anchor")
    ctx = LocalTLS(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=der)
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.hostname_checks_common_name = False
    ctx.check_hostname = True
    return ctx


def check_session(connection, settings):
    with connection.cursor() as cursor:
        cursor.execute("SET SESSION time_zone = '+00:00'")
        cursor.execute("SELECT CURRENT_USER(), DATABASE(), @@port, CURRENT_ROLE(), "
                       "@@session.sql_mode, @@session.time_zone, VERSION()")
        user, schema, port, roles, mode, zone, version = cursor.fetchone()
        if (user != settings.db_user + "@127.0.0.1" or schema != settings.db_name
                or port != 3307 or roles != "NONE" or zone != "+00:00"
                or version.split("-")[0] != "8.4.13"
                or not {"STRICT_TRANS_TABLES", "STRICT_ALL_TABLES"}.intersection(mode.split(","))):
            raise RuntimeError("Unexpected MySQL session")
        cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        if not cursor.fetchone()[1]:
            raise RuntimeError("Unencrypted MySQL session")


def build_engine(settings: Settings, role="web"):
    settings.require_target(role)
    url = URL.create("mysql+pymysql", username=settings.db_user,
                     password=settings.db_password.get_secret_value(),
                     host=settings.db_host, port=settings.db_port, database=settings.db_name)
    engine = create_engine(
        url, hide_parameters=True, poolclass=NullPool,
        connect_args={"ssl": tls_context(settings), "charset": "utf8mb4",
                      "connect_timeout": 4, "read_timeout": 15, "write_timeout": 15,
                      "local_infile": False},
    )

    @event.listens_for(engine, "connect", insert=True)
    def verify(connection, record):
        check_session(connection, settings)

    return engine


@contextmanager
def transaction(engine):
    with Session(engine, expire_on_commit=False) as session, session.begin():
        yield session
