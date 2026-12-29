"""Offline Windows rehearsal only. Use an authorized immutable copy and a private empty target."""
from cryptography.fernet import Fernet
from app.modules.operations.archive import digest


def rewrap(source, target, owner, key):
    from tools.local_backup import protect
    if source.is_symlink() or not source.is_file() or source.stat().st_size>8_000_000:
        raise ValueError("Invalid evidence file")
    cipher=Fernet(key)
    data=protect(source.read_bytes(),decrypt=True)
    if not data or source.name!=digest(str(owner).encode()+b":"+data):
        raise ValueError("Evidence ownership or content mismatch")
    destination=target/source.name
    with destination.open("xb") as stream:
        stream.write(cipher.encrypt(data))
    if cipher.decrypt(destination.read_bytes())!=data:
        raise ValueError("Evidence verification failed")
