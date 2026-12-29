"""Secrets and limits for the single-process local service."""
from collections import deque
from datetime import UTC, datetime
import hashlib
import hmac
import secrets
from threading import Lock
from time import monotonic

import jwt
from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


def now():
    return datetime.now(UTC)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password):
    return Argon2id(salt=secrets.token_bytes(16), length=32, iterations=3,
                    lanes=1, memory_cost=32768).derive_phc_encoded(password.encode())


def password_ok(encoded, password):
    try:
        Argon2id.verify_phc_encoded(password.encode(), encoded)
        return True
    except (InvalidKey, ValueError):
        return False


class Denied(Exception):
    def __init__(self, status=403, message="This action is unavailable."):
        self.status = status
        self.message = message


class Security:
    def __init__(self):
        # Isolated default. The secure launcher and deployed runtime supply persistent keys.
        self.key = secrets.token_bytes(48)
        self.dummy = password_hash(secrets.token_urlsafe())
        self.buckets = {}
        self.lock = Lock()

    def limit(self, action, identity, count=6, seconds=600):
        ts = monotonic()
        key = (action, digest(identity))
        with self.lock:
            if len(self.buckets) >= 4096:
                self.buckets = {k: q for k, q in self.buckets.items() if q and q[-1] > ts}
            if key not in self.buckets and len(self.buckets) >= 4096:
                raise Denied(429, "Please wait before trying again.")
            queue = self.buckets.setdefault(key, deque())
            while queue and queue[0] <= ts:
                queue.popleft()
            if len(queue) >= count:
                raise Denied(429, "Please wait before trying again.")
            queue.append(ts + seconds)

    def csrf(self):
        nonce = secrets.token_hex(32)
        return nonce + "." + hmac.digest(self.key, nonce.encode(), "sha256").hex()

    def valid_csrf(self, cookie, submitted):
        if not cookie or not cookie.isascii() or not isinstance(submitted, str) or not submitted.isascii():
            return False
        nonce, _, mac = cookie.partition(".")
        return (secrets.compare_digest(cookie, submitted)
                and secrets.compare_digest(hmac.digest(self.key, nonce.encode(), "sha256").hex(), mac))

    def sign(self, user_id, sid, kind, expires, workspace=None):
        return jwt.encode({"sub": str(user_id), "sid": sid, "jti": secrets.token_hex(32),
                           "iss": "teamfund", "aud": "teamfund-browser", "kind": kind, "workspace": workspace,
                           "iat": now(), "exp": expires}, self.key, algorithm="HS256")

    def decode(self, token, kind):
        try:
            claims = jwt.decode(token or "", self.key, algorithms=["HS256"],
                                audience="teamfund-browser", issuer="teamfund",
                                options={"require": ["sub", "sid", "jti", "exp", "iat", "kind"]})
            if claims["kind"] == kind:
                return claims
        except jwt.InvalidTokenError:
            pass
        raise Denied(401, "Please sign in again.")
