from types import SimpleNamespace

import httpx

from music import mobile_auth
from music.api.web_account import ACCOUNT_PREFIX, COOKIE_NAME
from music.application import create_app
from music.core.config import Settings
from music.mobile_auth import MobileAuth

PREFIX = "/api/mobile/v1"
PASSWORD = "local integration passphrase"


class Mailbox:
    ready = True

    def __init__(self):
        self.messages = {}

    async def send_code(self, email, code):
        self.messages[email] = code


async def test_public_mobile_registration_and_personal_isolation(tmp_path, monkeypatch):
    async def fixture_hash(self, password, encoded=None):
        return "salt$" + password

    monkeypatch.setattr(MobileAuth, "password_hash", fixture_hash)
    store = Mailbox()
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'mobile.db'}",
        mobile_public=True,
        mail_code_secret="local test fixture",
        _env_file=None,
    )
    app = create_app(settings, migrate_on_start=True, mailer=store)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://music.test"
        ) as client,
    ):
        assert (await client.get("/api/health")).json() == {"status": "ok", "database": "ok"}
        sources = await client.get(PREFIX + "/sources")
        assert [item["id"] for item in sources.json() if item["enabled"]] == [
            "kuwo",
            "netease",
            "kugou",
            "audius",
            "fma",
        ]
        for removed in ("soda", "qq"):
            assert (
                await client.get(PREFIX + "/search", params={"source": removed, "q": "歌曲"})
            ).status_code == 400
        assert (await client.get("/api/sources")).status_code == 200
        assert (await client.get("/api/miniprogram/identity")).status_code == 404
        assert (
            await client.post("/api/desktop/personal", json={"action": "profile.get"})
        ).status_code == 404
        assert (
            await client.post(PREFIX + "/personal", json={"action": "profile.get"})
        ).status_code == 401

        async def register(address):
            registered = await client.post(
                PREFIX + "/auth/register", json={"email": address, "password": PASSWORD}
            )
            assert registered.status_code == 202, registered.text
            pending = registered.json()
            assert "access_token" not in pending and "code" not in pending
            attempt = {"email": address, "registration_id": pending["registration_id"]}
            return attempt

        first = "alice@example.com"
        pending = await register(first)
        assert (
            await client.post(PREFIX + "/auth/login", json={"email": first, "password": PASSWORD})
        ).status_code == 401
        wrong_code = "000000" if store.messages[first] != "000000" else "111111"
        assert (
            await client.post(PREFIX + "/auth/verify", json={**pending, "code": wrong_code})
        ).status_code == 400
        alice = await client.post(
            PREFIX + "/auth/verify", json={**pending, "code": store.messages[first]}
        )
        assert alice.status_code == 201, alice.text
        assert (
            await client.post(
                PREFIX + "/auth/verify", json={**pending, "code": store.messages[first]}
            )
        ).status_code == 400
        alice = alice.json()
        second = "bob@example.com"
        bob = (
            await client.post(
                PREFIX + "/auth/verify",
                json={
                    **await register(second),
                    "code": store.messages[second],
                },
            )
        ).json()

        async def personal(account, action, **data):
            return await client.post(
                PREFIX + "/personal",
                json={"action": action, "data": data},
                headers={"Authorization": "Bearer " + account["access_token"]},
            )

        song = {"source": "soda", "source_track_id": "42", "title": "歌曲", "artist": "歌手"}
        marked = await personal(
            alice, "mark.set", kind="favorite", value=True, opId="op-1", song=song
        )
        assert marked.status_code == 200, marked.text
        assert marked.json()["data"]["favorite"][0]["key"] == "soda:42"
        assert (await personal(bob, "profile.get")).json()["data"]["favorite"] == []
        assert (await personal(bob, "profile.get", userKey="alice")).status_code == 400
        old_data = {
            "favorite": [{"song": song, "at": 1700000000000}],
            "search": [{"key": "旧搜索", "query": "旧搜索", "at": 1700000000000}],
        }
        for _ in range(2):
            merged = await personal(bob, "profile.import", **old_data)
            assert [entry["key"] for entry in merged.json()["data"]["favorite"]] == ["soda:42"]
            assert [entry["key"] for entry in merged.json()["data"]["search"]["items"]] == [
                "旧搜索"
            ]

        rotated = await client.post(
            PREFIX + "/auth/refresh", json={"refresh_token": alice["refresh_token"]}
        )
        assert rotated.status_code == 200
        assert (await personal(alice, "profile.get")).status_code == 401
        assert (await personal(rotated.json(), "profile.get")).json()["data"]["favorite"]
        resume_data = {"refresh_token": rotated.json()["refresh_token"]}
        lost = await client.post(PREFIX + "/auth/resume", json=resume_data)
        resumed = await client.post(PREFIX + "/auth/resume", json=resume_data)
        assert lost.status_code == resumed.status_code == 200
        assert resumed.json()["refresh_token"] == resume_data["refresh_token"]
        assert (await personal(lost.json(), "profile.get")).status_code == 401
        assert (await personal(resumed.json(), "profile.get")).json()["data"]["favorite"]
        assert (await client.post(PREFIX + "/auth/revoke", json=resume_data)).status_code == 200
        assert (await client.post(PREFIX + "/auth/resume", json=resume_data)).status_code == 401
        assert (await personal(resumed.json(), "profile.get")).status_code == 401
        recovered = await client.post(
            PREFIX + "/auth/recover",
            json={
                "email": first,
                "password": "different long passphrase",
                "recovery_code": alice["recovery_code"],
            },
        )
        assert recovered.status_code == 200
        assert (await personal(rotated.json(), "profile.get")).status_code == 401
        assert (await personal(recovered.json(), "profile.get")).json()["data"]["favorite"]

        page = await client.get(
            "/song", params={"s": "kugou", "t": "42", "q": "<song>", "a": "歌手"}
        )
        assert page.status_code == 200 and "&lt;song&gt;" in page.text and "<song>" not in page.text


async def test_browser_cookie_survives_restart_and_shares_mobile_account(tmp_path, monkeypatch):
    clock = [1_800_000_000]
    monkeypatch.setattr(mobile_auth, "time", SimpleNamespace(time=lambda: clock[0]))
    mailbox = Mailbox()
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'accounts.db'}",
        mobile_public=True,
        mail_code_secret="local test fixture",
        _env_file=None,
    )
    app = create_app(settings, migrate_on_start=True, mailer=mailbox)
    origin = "https://music.test"
    email = "listener@example.com"
    credentials = {"email": email, "password": PASSWORD}
    auth = ACCOUNT_PREFIX + "/auth"

    def browser(cookies=None):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=origin,
            headers={"Origin": origin},
            cookies=cookies,
        )

    async with app.router.lifespan_context(app):
        async with browser() as first:
            assert (await first.get(auth + "/session")).json() == {"email": None}
            rejected = await first.post(
                auth + "/register", json=credentials, headers={"Origin": "https://other.test"}
            )
            assert rejected.status_code == 403 and not mailbox.messages
            pending = await first.post(auth + "/register", json=credentials)
            response = await first.post(
                auth + "/verify",
                json={
                    "email": email,
                    "registration_id": pending.json()["registration_id"],
                    "code": mailbox.messages[email],
                },
            )
            assert response.status_code == 201
            assert response.headers["cache-control"] == "private, no-store"
            set_cookie = response.headers["set-cookie"].lower()
            for attribute in ("httponly", "secure", "samesite=strict", "path=/", "max-age=2592000"):
                assert attribute in set_cookie
            assert "domain=" not in set_cookie
            recovery = response.json()["recovery_code"]
            assert set(response.json()) == {"email", "recovery_code"}
            saved = httpx.Cookies(first.cookies)

        clock[0] += 2 * 86400
        async with browser(saved) as reopened, browser() as other:
            restored = await reopened.get(auth + "/session")
            assert restored.json() == {"email": email}
            assert "Max-Age=2592000" in restored.headers["set-cookie"]
            assert (
                await reopened.post(auth + "/logout", headers={"Sec-Fetch-Site": "same-site"})
            ).status_code == 403
            mobile = (await other.post(PREFIX + "/auth/login", json=credentials)).json()
            mobile_headers = {"Authorization": "Bearer " + mobile["access_token"]}
            song = {"source": "kugou", "source_track_id": "42", "title": "歌曲", "artist": "歌手"}
            mark = {
                "action": "mark.set",
                "data": {
                    "kind": "favorite",
                    "value": True,
                    "opId": "browser-42",
                    "song": song,
                },
            }
            changed = await reopened.post(
                ACCOUNT_PREFIX + "/personal", json={**mark, "email": "old@example.com"}
            )
            assert (
                changed.status_code == 409 and changed.json()["error"]["code"] == "account_changed"
            )
            before = await other.post(
                PREFIX + "/personal", json={"action": "profile.get"}, headers=mobile_headers
            )
            assert not before.json()["data"]["favorite"]
            marked = await reopened.post(
                ACCOUNT_PREFIX + "/personal", json={**mark, "email": email}
            )
            assert marked.status_code == 200, marked.text
            snapshot = await other.post(
                PREFIX + "/personal", json={"action": "profile.get"}, headers=mobile_headers
            )
            assert snapshot.json()["data"]["favorite"][0]["key"] == "kugou:42"
            assert (await reopened.post(auth + "/logout")).status_code == 200
            assert not reopened.cookies.get(COOKIE_NAME)
            assert (
                await reopened.get(PREFIX + "/auth/me", headers=mobile_headers)
            ).status_code == 200

            async with browser(saved) as old:
                assert (await old.get(auth + "/session")).json() == {"email": None}

            assert (await reopened.post(auth + "/login", json=credentials)).status_code == 200
            recovered = await other.post(
                PREFIX + "/auth/recover",
                json={
                    "email": email,
                    "recovery_code": recovery,
                    "password": "new browser recovery passphrase",
                },
            )
            assert recovered.status_code == 200
            assert (await reopened.get(auth + "/session")).json()["email"] is None
            assert (
                await reopened.post(
                    auth + "/login",
                    json={
                        **credentials,
                        "password": "new browser recovery passphrase",
                    },
                )
            ).status_code == 200
            clock[0] += mobile_auth.REFRESH_SECONDS
            assert (await reopened.get(auth + "/session")).json()["email"] is None
