"""Interactive Windows-only logical backup. No database restore or SQL output."""
import ctypes as ct
from datetime import datetime, UTC
import hashlib
import os
from pathlib import Path
import ssl
import subprocess
import sys

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path(os.environ["LOCALAPPDATA"]) / "TeamFund" / "Backups"
DUMP = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe"
CA = Path(r"C:\Program Files\TeamFund\Trust\mysql80-ca.pem")
MAGIC = b"TFMYSQL1"
CHUNK = 1024 * 1024


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def protect(data, decrypt=False):
    buf = ct.create_string_buffer(data)
    source = Blob(len(data), ct.addressof(buf))
    result = Blob()
    api = ct.windll.crypt32
    call = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not call(ct.byref(source), None, None, None, None, 1, ct.byref(result)):
        raise ct.WinError()
    try:
        return ct.string_at(result.data, result.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.data))


def seal(stream, output):
    key, nonce = os.urandom(32), os.urandom(12)
    wrapped = protect(key)
    header = MAGIC + len(wrapped).to_bytes(4) + wrapped + nonce
    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(header)
    output.write(header)
    digest = hashlib.sha256()
    while block := stream.read(CHUNK):
        digest.update(block)
        output.write(cipher.update(block))
    output.write(cipher.finalize())
    output.write(cipher.tag)
    return digest.digest()


def verify(path, *, teamfund=False):
    """Read back and authenticate the entire file, never emit database data."""
    with path.open("rb") as f:
        head = f.read(12)
        size = int.from_bytes(head[8:])
        if head[:8] != MAGIC or not 0 < size < 65536:
            raise ValueError("Invalid header")
        wrapped, nonce = f.read(size), f.read(12)
        start = f.tell()
        f.seek(-16, 2)
        remaining = f.tell() - start
        cipher = Cipher(algorithms.AES(protect(wrapped, True)),
                        modes.GCM(nonce, f.read(16))).decryptor()
        cipher.authenticate_additional_data(head + wrapped + nonce)
        f.seek(start)
        digest = hashlib.sha256()
        tail = b""
        markers = {b"USE " + bytes([96]) + b"mysql" + bytes([96]),
                   b"INSERT INTO " + bytes([96]) + b"user" + bytes([96]),
                   b"CREATE TABLE " + bytes([96]) + b"db" + bytes([96])}
        if teamfund:
            markers = {b"USE `teamfund_dev`", b"USE `teamfund_test`"}
            for table in (b"users", b"audit_events", b"journals", b"journal_lines"):
                markers.add(b"CREATE TABLE `" + table + b"`")
        while remaining > 0:
            block = f.read(min(CHUNK, remaining))
            if not block:
                raise ValueError("Truncated dump")
            remaining -= len(block)
            plain = cipher.update(block)
            digest.update(plain)
            section = tail + plain
            markers = {m for m in markers if m not in section}
            tail = section[-512:]
        cipher.finalize()
        if markers or b"-- Dump completed on" not in tail:
            raise ValueError("Missing account state or completion marker")
        return digest.digest()


def backup(*, teamfund=False):
    der = ssl.PEM_cert_to_DER_cert(CA.read_text(encoding="ascii"))
    if hashlib.sha256(der).hexdigest() != "9f96e999f50b9175553b5526bad3dd0812518ae75ff1c2b80e9cc374e1f6ab07":
        raise ValueError("CA changed")
    path = ROOT / datetime.now(UTC).strftime("mysql80-%Y%m%dT%H%M%S%fZ.partial")
    args = [DUMP, "--no-defaults", "--protocol=TCP", "--host=127.0.0.1", "--port=3306",
            "--ssl-mode=VERIFY_CA", "--ssl-ca=" + str(CA), "--tls-version=TLSv1.2,TLSv1.3",
            "--user=root", "--password", "--all-databases", "--single-transaction",
            "--quick", "--routines", "--events", "--triggers", "--hex-blob",
            "--set-gtid-purged=OFF", "--default-character-set=utf8mb4", "--dump-date"]
    if teamfund:
        path = path.with_name("teamfund-" + path.name)
        args.remove("--all-databases")
        args.extend(["--no-tablespaces", "--databases", "teamfund_dev", "teamfund_test"])
    env = dict(os.environ)
    env.pop("MYSQL_PWD", None)
    env["MYSQL_TEST_LOGIN_FILE"] = str(path.with_suffix(".no-login"))
    print("TeamFund | MySQL80 encrypted backup. Enter your existing MySQL root password privately.", flush=True)
    with path.open("xb") as output:
        with subprocess.Popen(args, stdout=subprocess.PIPE, env=env) as process:
            try:
                checksum = seal(process.stdout, output)
            except BaseException:
                process.kill()
                raise
            if process.wait():
                raise RuntimeError("mysqldump failed")
        output.flush()
        os.fsync(output.fileno())
    if verify(path, teamfund=teamfund) != checksum:
        raise ValueError("Read-back failed")
    destination = path.with_suffix(".tfbackup")
    path.rename(destination)
    print("Encrypted backup verified:", destination.name)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 2 and sys.argv[1].endswith(".tfbackup"):
            path = Path(sys.argv[1])
            verify(path, teamfund=path.name.startswith("teamfund-mysql80-"))
            print("Verified")
        elif sys.argv[1:] == ["--teamfund"]:
            backup(teamfund=True)
        elif len(sys.argv) == 1:
            backup()
        else:
            raise ValueError("Invalid arguments")
    except Exception as exc:
        print("Backup not verified:", type(exc).__name__)
        sys.exit(1)
