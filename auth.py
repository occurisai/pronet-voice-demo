"""Login for the supervisor page.

    python -m auth add NAME     # asks for a password and prints a line for .env

Logins live in .env as SUPERVISOR_LOGINS=name:salt:hash,name:salt:hash. Passwords are never stored, only PBKDF2 hashes.
With no logins set, the supervisor page answers only on this computer (localhost), as it did before there was a login,
so a server put online without logins stays closed.

Settings, all optional: SESSION_SECRET (signs the login cookie; without it a new one is made at each start, which signs
everyone out), SESSION_HOURS (how long a login lasts, 8), LOGIN_TRIES (wrong passwords before a name is paused, 5) and
LOGIN_PAUSE_MINUTES (how long, 15).
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from dataclasses import dataclass, field

COOKIE = "supervisor"
ROUNDS = 200_000
LOCAL = {"127.0.0.1", "::1"}


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ROUNDS).hex()


def login_line(name: str, password: str) -> str:
    if not name or any(c in name for c in ":,") or len(password) < 12:
        raise ValueError("the name can't hold : or , and the password needs at least 12 characters")
    salt = secrets.token_hex(16)
    return f"{name}:{salt}:{hash_password(password, salt)}"


def _number(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value else default


@dataclass
class Logins:
    users: dict[str, tuple[str, str]]  # name -> (salt, hash)
    secret: bytes
    hours: float = 8
    tries: int = 5
    pause_minutes: float = 15
    _failed: dict[str, list[float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_env(cls) -> Logins:
        users = {}
        for entry in filter(None, (e.strip() for e in (os.getenv("SUPERVISOR_LOGINS") or "").split(","))):
            name, salt, digest = entry.split(":")
            users[name] = (salt, digest)
        secret = (os.getenv("SESSION_SECRET") or "").encode() or secrets.token_bytes(32)
        return cls(users, secret, _number("SESSION_HOURS", 8), int(_number("LOGIN_TRIES", 5)),
                   _number("LOGIN_PAUSE_MINUTES", 15))

    @property
    def on(self) -> bool:
        return bool(self.users)

    def paused(self, name: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            recent = [t for t in self._failed.get(name, []) if t > now - self.pause_minutes * 60]
            self._failed[name] = recent
            return len(recent) >= self.tries

    def check(self, name: str, password: str, now: float | None = None) -> str | None:
        """A cookie value if the password is right, otherwise None. Every name does the same work."""
        if self.paused(name, now):
            return None
        salt, digest = self.users.get(name, ("00" * 16, ""))
        right = hmac.compare_digest(hash_password(password, salt), digest) and name in self.users
        if not right:
            with self._lock:
                self._failed.setdefault(name, []).append(time.time() if now is None else now)
            return None
        with self._lock:
            self._failed.pop(name, None)
        return self.sign(name, now)

    def sign(self, name: str, now: float | None = None) -> str:
        body = base64.urlsafe_b64encode(json.dumps(
            {"name": name, "until": (time.time() if now is None else now) + self.hours * 3600}).encode()).decode()
        return f"{body}.{hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()}"

    def who(self, cookie: str | None, now: float | None = None) -> str | None:
        """The name in a valid, unexpired cookie, or None."""
        if not cookie or "." not in cookie:
            return None
        body, signature = cookie.rsplit(".", 1)
        if not hmac.compare_digest(hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest(), signature):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(body.encode()))
        except ValueError:
            return None
        still = data.get("until", 0) > (time.time() if now is None else now)
        return data["name"] if still and data.get("name") in self.users else None

    def allowed(self, cookie: str | None, client: str | None) -> bool:
        """With logins set, a valid cookie. Without, only this computer."""
        return self.who(cookie) is not None if self.on else (client or "") in LOCAL


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] != "add":
        sys.exit("usage: python -m auth add NAME")
    password = getpass.getpass("Password, at least 12 characters: ")
    if password != getpass.getpass("Again: "):
        sys.exit("The two passwords differ.")
    print("Add this to SUPERVISOR_LOGINS in .env, separated by commas from any others:")
    print(login_line(sys.argv[2], password))


if __name__ == "__main__":
    main()
