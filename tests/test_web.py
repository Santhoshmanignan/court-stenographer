"""Run with pytest and pgserver installed. No external credentials required."""

import re
import uuid
import pytest
import httpx

pgserver = pytest.importorskip("pgserver")
import psycopg
from starlette.testclient import TestClient
from app import web


def test_private_desks(tmp_path, monkeypatch):
    server = pgserver.get_server(tmp_path / "pg")
    monkeypatch.setenv("DATABASE_URL", server.get_uri())
    monkeypatch.setenv("SUPABASE_URL", "https://example.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public")
    monkeypatch.setenv("DESK_KEY", "ab" * 32)
    monkeypatch.setenv("GEMINI_API_KEY", "shared-secret")
    users = {name: uuid.uuid4() for name in ("first", "second")}

    async def auth(path, data, token=None):
        if path in ("signup", "recover"):
            return {}
        if path == "user":
            assert token in ("verified", "link")
            return {"id": users["first"], "email": "first"}
        if path == "verify":
            assert data["type"] == "recovery"
            return {"user": {"id": users[data["email"]]}, "access_token": "verified"}
        return {
            "access_token": "verified",
            "user": {
                "id": users[data["email"]],
                "email": data["email"],
                "email_confirmed_at": "today",
            }
        }

    monkeypatch.setattr(web, "provider", auth)
    monkeypatch.setattr(
        web.main.gemini_service,
        "test_api_key",
        lambda key: {"ok": key == "shared-secret"},
    )
    origin = "https://desk.test"
    with TestClient(web.app, base_url=origin, headers={"Origin": origin}) as client:

        def login(name):
            assert client.post("/account/login", json={"email": name}).is_success
            tab = re.search('window.deskTab="(.*?)"', client.get("/").text)[1]
            client.headers["X-Desk-Tab"] = tab
            return tab

        assert client.get("/api/cases").status_code == 401
        assert (
            client.post(
                "/account/login", headers={"Origin": "https://elsewhere.test"}
            ).status_code
            == 403
        )
        credentials = {"email": "first", "password": "example password"}
        assert client.post("/account/signup", json=credentials).is_success
        assert client.post("/account/recover", json={"email": "first"}).is_success
        login("first")
        assert client.post("/api/change-password", json={
            "current": "original password", "new": "changed password",
            "confirm": "changed password",
        }).is_success
        assert client.post(
            "/account/reset", json={**credentials, "code": "123456"}
        ).is_success
        assert client.get("/api/settings").status_code == 401
        login("first")
        reset = {**credentials, "recovery_token": "link"}
        assert (
            client.post("/account/reset", json={**reset, "email": "second"}).status_code
            == 400
        )
        assert client.post("/account/reset", json=reset).is_success
        assert client.get("/api/settings").status_code == 401
        tab = login("first")
        assert client.get("/api/access").json()["email"] == "first"
        settings = client.get("/api/settings")
        assert settings.json()["text_model"] == "gemini-3.5-flash-lite"
        client.post("/api/settings", json={"text_model": "gemini-4-hydrogen"})
        assert client.get("/api/settings").json()["text_model"] == "gemini-4-hydrogen"
        assert (
            settings.json()["key_source"] == "shared" and "secret" not in settings.text
        )
        assert client.post("/api/settings/test-key", json={}).json()["ok"]
        assert (
            client.post(
                "/api/settings", json={"gemini_api_key": "private-secret"}
            ).json()["key_source"]
            == "personal"
        )
        assert "private-secret" not in client.get("/api/settings").text
        for path in ("cases", "documents"):
            assert client.post("/api/" + path, json={"id": "mine"}).is_success
        url = "/api/workspace?case=mine"
        assert client.post(url, json={"text": "draft"}).is_success
        assert client.post(url, json={}).status_code == 409
        audio = "/api/clips?case=mine"
        name = client.post(audio, content=b"sample").json()["clips"][0]
        clip = audio + "&name=" + name
        assert client.get(clip).content == b"sample"
        login("second")
        assert client.get("/api/settings").json()["key_source"] == "shared"
        assert client.get(clip).status_code == 404
        assert client.get(url).json() == {}
        assert client.post(url, json={}, headers={"X-Desk-Tab": tab}).status_code == 401
        for path in ("cases", "documents"):
            assert client.get("/api/" + path).json()[path] == []
            assert not client.delete("/api/" + path + "/mine").json()["ok"]
        login("first")
        assert client.get(url).json()["text"] == "draft"
        assert client.get("/api/documents").json()["documents"][0]["id"] == "mine"
        assert (
            client.post(
                "/api/settings", json={"clear_api_key": True, "gemini_api_key": ""}
            ).json()["key_source"]
            == "shared"
        )
        with psycopg.connect(server.get_uri()) as db:
            db.execute(
                "UPDATE desk.usage SET calls=60 WHERE account=%s",
                (str(users["first"]),),
            )
        assert client.post("/api/settings/test-key", json={}).status_code == 429
        with psycopg.connect(server.get_uri()) as db:
            db.execute("UPDATE desk.usage SET calls=300 WHERE account='all'")
        login("second")
        assert client.post("/api/settings/test-key", json={}).status_code == 429
        assert client.post("/api/access", json={"action": "lock"}).is_success
        assert client.get(url).status_code == 401


@pytest.mark.parametrize(
    "action,code,status,message",
    [
        ("signup", "over_email_send_rate_limit", 429, "Email sending limit"),
        ("login", "invalid_credentials", 400, "Create account"),
        ("login", "email_not_confirmed", 400, "Confirm your email"),
        ("signup", "email_address_not_authorized", 403, "custom email sender"),
    ],
)
def test_auth_errors(monkeypatch, action, code, status, message):
    async def reject(*args):
        response = httpx.Response(
            status,
            json={"error_code": code},
            request=httpx.Request("POST", "https://example.test"),
        )
        response.raise_for_status()

    monkeypatch.setattr(web, "provider", reject)
    client = TestClient(
        web.app, base_url="https://desk.test", headers={"Origin": "https://desk.test"}
    )
    result = client.post(
        "/account/" + action,
        json={"email": "sample@example.test", "password": "test-password"},
    )
    assert result.status_code == status
    assert message in result.json()["error"]


def test_username_desks(tmp_path, monkeypatch):
    server = pgserver.get_server(tmp_path / "pg")
    for key, value in {
        "DATABASE_URL": server.get_uri(),
        "SUPABASE_URL": "https://example.test",
        "SUPABASE_PUBLISHABLE_KEY": "test",
        "DESK_KEY": "ef" * 32,
    }.items():
        monkeypatch.setenv(key, value)

    async def no_email(*args):
        raise AssertionError("Username flow must never send email")

    monkeypatch.setattr(web, "provider", no_email)
    origin = "https://desk.test"
    with TestClient(web.app, base_url=origin, headers={"Origin": origin}) as client:

        def request(action, name="Judge_1", pw="example pass 123"):
            return client.post(
                "/account/" + action, json={"username": name, "password": pw}
            )

        def login(name):
            assert request("login", name).json()["ok"]
            client.headers["X-Desk-Tab"] = re.search(
                'window.deskTab="(.*?)"', client.get("/").text
            )[1]

        assert request("signup", "first@example.test").status_code == 400
        assert request("signup").is_success
        assert request("signup", "judge_1").status_code == 409
        assert request("recover").status_code == 400
        assert request("login", pw="wrong password").status_code == 400
        login("judge_1")
        assert (
            client.get("/api/settings").json()["text_model"] == "gemini-3.5-flash-lite"
        )
        assert client.post("/api/documents", json={"id": "sample"}).is_success
        assert client.post("/api/access", json={"action": "lock"}).is_success
        assert request("signup", "another").is_success
        login("another")
        assert client.get("/api/documents").json()["documents"] == []
        login("JUDGE_1")
        assert "Change password" in client.get("/").text
        change = {"current": "example pass 123", "new": "replacement123", "confirm": "replacement123"}
        url = "/api/change-password"
        assert client.post(url, json={**change, "current": "wrong"}).status_code == 400
        assert client.post(url, json={**change, "confirm": "different"}).status_code == 400
        assert client.post(url, json=change).is_success
        assert request("login").status_code == 400
        assert request("login", pw=change["new"]).is_success
        client.headers["X-Desk-Tab"] = re.search(
            'window.deskTab="(.*?)"', client.get("/").text
        )[1]
        assert client.get("/api/documents").json()["documents"][0]["id"] == "sample"
        with psycopg.connect(server.get_uri()) as db:
            assert (
                db.execute("SELECT password_hash FROM desk.usernames")
                .fetchone()[0]
                .startswith("$argon2id$")
            )
            db.execute(
                "UPDATE desk.auth_limits SET attempts=10 WHERE bucket='login:judge_1'"
            )
        assert request("login").status_code == 429
