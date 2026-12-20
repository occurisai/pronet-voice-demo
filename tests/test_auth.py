"""The supervisor login (auth.py)."""
import secrets

import pytest

from auth import Logins, hash_password, login_line


@pytest.fixture
def logins():
    password = secrets.token_urlsafe(16)
    name, salt, digest = login_line("sana", password).split(":")
    return Logins({name: (salt, digest)}, secrets.token_bytes(32), hours=8, tries=3, pause_minutes=15), password


def test_the_password_is_never_stored():
    password = secrets.token_urlsafe(16)
    line = login_line("sana", password)
    assert password not in line and line.split(":")[2] == hash_password(password, line.split(":")[1])


@pytest.mark.parametrize("name, password", [("a:b", "x" * 12), ("a,b", "x" * 12), ("", "x" * 12), ("sana", "short")])
def test_bad_names_and_short_passwords_are_refused(name, password):
    with pytest.raises(ValueError):
        login_line(name, password)


def test_a_right_password_gives_a_cookie_for_that_name(logins):
    logins, password = logins
    assert logins.who(logins.check("sana", password)) == "sana"
    assert logins.check("sana", password + "x") is None and logins.check("nobody", password) is None


def test_guessing_pauses_the_name_even_for_the_right_password(logins):
    logins, password = logins
    for _ in range(3):
        logins.check("sana", "guess", now=1000)
    assert logins.check("sana", password, now=1001) is None
    assert logins.check("sana", password, now=1000 + 15 * 60 + 1) is not None  # the pause ends


def test_a_cookie_expires(logins):
    logins, _ = logins
    cookie = logins.sign("sana", now=0)
    assert logins.who(cookie, now=8 * 3600 - 1) == "sana" and logins.who(cookie, now=8 * 3600 + 1) is None


def test_a_cookie_for_a_removed_name_stops_working(logins):
    logins, _ = logins
    cookie = logins.sign("sana")
    logins.users.clear()
    assert logins.who(cookie) is None


def test_without_logins_only_this_computer_is_let_in():
    open_ = Logins({}, b"k")
    assert open_.allowed(None, "127.0.0.1") and open_.allowed(None, "::1")
    assert not open_.allowed(None, "10.0.0.2") and not open_.allowed(None, "testclient") and not open_.allowed(None, None)


def test_settings_come_from_the_environment(monkeypatch):
    line = login_line("sana", secrets.token_urlsafe(16))
    monkeypatch.setenv("SUPERVISOR_LOGINS", f"{line}, {login_line('omar', secrets.token_urlsafe(16))}")
    monkeypatch.setenv("SESSION_HOURS", "2")
    monkeypatch.setenv("LOGIN_TRIES", "4")
    loaded = Logins.from_env()
    assert set(loaded.users) == {"sana", "omar"} and loaded.hours == 2 and loaded.tries == 4 and loaded.on


def test_no_logins_in_the_environment(monkeypatch):
    monkeypatch.delenv("SUPERVISOR_LOGINS", raising=False)
    assert not Logins.from_env().on


def _app_with_login(monkeypatch, open_page=False):
    from fastapi.testclient import TestClient

    from bank.mock import MockBank
    from server import create_app
    password = secrets.token_urlsafe(16)
    name, salt, digest = login_line("sana", password).split(":")
    if open_page:
        monkeypatch.setenv("OPEN_CALL_PAGE", "1")
    app = create_app(MockBank(), logins=Logins({name: (salt, digest)}, secrets.token_bytes(32)))
    return TestClient(app, client=("203.0.113.9", 5000), follow_redirects=False), password


def test_signing_in_from_the_call_page_returns_there(monkeypatch):
    web, password = _app_with_login(monkeypatch)
    assert web.get("/").headers["location"] == "/login?next=/"
    answer = web.post("/login", data={"name": "sana", "password": password, "next": "/"})
    assert answer.headers["location"] == "/" and web.post("/calls", json={"caller_number": "03000000001"}).status_code == 201


def test_after_signing_in_only_our_own_pages_are_destinations(monkeypatch):
    web, password = _app_with_login(monkeypatch)
    answer = web.post("/login", data={"name": "sana", "password": password, "next": "https://evil.example"})
    assert answer.headers["location"] == "/supervisor"


def test_open_call_page_leaves_calls_open_but_not_the_supervisor(monkeypatch):
    web, _ = _app_with_login(monkeypatch, open_page=True)
    assert web.post("/calls", json={"caller_number": "03000000001"}).status_code == 201
    assert web.get("/desk").status_code == 401


def test_a_public_domain_makes_the_cookie_secure(monkeypatch):
    monkeypatch.setenv("DEMO_DOMAIN", "demo.example.com")
    web, password = _app_with_login(monkeypatch)
    answer = web.post("/login", data={"name": "sana", "password": password})
    assert "secure" in answer.headers["set-cookie"].lower() and "httponly" in answer.headers["set-cookie"].lower()
