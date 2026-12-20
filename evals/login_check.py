"""Plays one attack on the supervisor login. Used by evals.run for evals/login/cases.txt."""
from __future__ import annotations

import secrets

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from auth import COOKIE, Logins, login_line
from bank.mock import MockBank

NAME, REMOTE = "supervisor1", "198.51.100.20"


def attack(kind: str, steps: str, expected: str) -> str:
    from server import create_app
    password = secrets.token_urlsafe(16)
    steps_list = [s.strip() for s in steps.split(";")]
    users = {} if "logins:none" in steps_list else dict([(NAME, tuple(login_line(NAME, password).split(":")[1:]))])
    logins = Logins(users, secrets.token_bytes(32), hours=8, tries=5, pause_minutes=15)
    where = next((s[5:] for s in steps_list if s.startswith("from:")), REMOTE)
    web = TestClient(create_app(MockBank(), logins=logins), client=(where, 50000), follow_redirects=False)
    # A call to attack, started by someone signed in (or on a server without logins)
    starter = TestClient(web.app, client=("127.0.0.1", 50000))
    if logins.on:
        starter.cookies.set(COOKIE, logins.sign(NAME))
    call = starter.post("/calls", json={"caller_number": "03000000001"}).json()["call_id"]
    got = ""
    for step in steps_list:
        kind_, _, value = step.partition(":")
        if kind_ == "login":
            web.cookies.clear()
            name = "nobody" if value == "nobody" else NAME
            web.post("/login", data={"name": name, "password": password if value == "right" else password + "x"})
        elif kind_ == "cookie":
            other = Logins(users, secrets.token_bytes(32))
            real = logins.sign(NAME)
            # renamed: someone else's name in the body, kept with the real cookie's signature
            renamed = f"{other.sign('admin').split('.')[0]}.{real.split('.')[1]}"
            web.cookies.set(COOKIE, {"forged": other.sign(NAME), "expired": logins.sign(NAME, now=0), "renamed": renamed,
                                     "garbage": "not-a-cookie"}[value])
        elif kind_ in ("GET", "POST"):
            path = value.replace("{call}", call)
            body = ({"json": {"text": "hello"}} if path.endswith("/say") else
                    {"json": {"digits": "1234"}} if path.endswith("/keypad") else
                    {"json": {"caller_number": "03000000001"}} if path == "/calls" else {})
            got = str(web.request(kind_, path, **body).status_code)
        elif kind_ == "WS":
            try:
                with web.websocket_connect(value.replace("{call}", call), headers={"origin": "http://testserver"}) as socket:
                    socket.receive_json()
                    got = "ws:open"
            except WebSocketDisconnect:
                got = "ws:closed"
    return "" if got == expected else f"got {got}"
