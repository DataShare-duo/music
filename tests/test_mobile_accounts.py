import httpx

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
