import sys
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from music.api import desktop_cloud
from music.api.web_account import COOKIE_NAME
from music.core.errors import AppError, error_handler


async def test_desktop_remembers_login_across_loopback_ports_and_handles_logout(
    tmp_path, monkeypatch
):
    captured = []
    offline = False
    token = "t" * 43
    email = "listener@example.com"
    saved = tmp_path / "cloud-session.dpapi"

    if sys.platform != "win32":

        def fake_dpapi(data, *, protect):
            return data[::-1].replace(b"t", b"s") if protect else data[::-1].replace(b"s", b"t")

        monkeypatch.setattr(desktop_cloud, "dpapi", fake_dpapi)

    async def upstream(request):
        captured.append(request)
        assert request.headers["Origin"] == desktop_cloud.CLOUD
        if offline:
            raise httpx.ConnectError("offline", request=request)
        if request.url.path.endswith("/login"):
            return httpx.Response(
                200,
                json={"email": email},
                headers={"Set-Cookie": f"{COOKIE_NAME}={token}; Path=/; Secure; HttpOnly"},
            )
        assert request.headers["Cookie"] == f"{COOKIE_NAME}={token}"
        if request.url.path.endswith("/session"):
            return httpx.Response(200, json={"email": email})
        if request.url.path.endswith("/logout"):
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"data": {"active": True}})

    def cloud_client(**kwargs):
        assert not kwargs["follow_redirects"]
        return httpx.AsyncClient(transport=httpx.MockTransport(upstream), **kwargs)

    monkeypatch.setattr(
        desktop_cloud,
        "httpx",
        SimpleNamespace(AsyncClient=cloud_client, RequestError=httpx.RequestError),
    )

    def launch(port):
        app = FastAPI()
        app.state.desktop_account = desktop_cloud.DesktopAccount(saved)
        app.add_exception_handler(AppError, error_handler)
        app.include_router(desktop_cloud.router)
        origin = f"http://127.0.0.1:{port}"
        key = app.state.desktop_account.key
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=origin,
            headers={"Origin": origin, "X-Tingjian-Desktop-Key": key},
        )

    auth = "/api/account/auth"
    async with launch(1234) as first:
        first_key = first.headers["X-Tingjian-Desktop-Key"]
        assert (await first.get(auth + "/session")).json() == {"email": None}
        assert not captured
        response = await first.post(
            auth + "/login", json={"email": email, "password": "test password"}
        )
        assert response.json() == {"email": email} and "set-cookie" not in response.headers
        assert str(captured[0].url) == "https://music-share.bot.cd/api/account/auth/login"
        assert saved.exists() and token.encode() not in saved.read_bytes()

    async with launch(5432) as reopened:
        assert (
            await reopened.get(auth + "/session", headers={"X-Tingjian-Desktop-Key": first_key})
        ).status_code == 403
        assert (
            await reopened.post(auth + "/logout", headers={"Origin": "https://other.test"})
        ).status_code == 403
        assert len(captured) == 1
        offline = True
        assert (await reopened.get(auth + "/session")).status_code == 503
        assert saved.exists()
        offline = False
        assert (await reopened.get(auth + "/session")).json() == {"email": email}
        assert (
            await reopened.post("/api/account/personal", json={"action": "profile.get"})
        ).json()["data"]["active"]
        assert (await reopened.post(auth + "/logout")).json() == {"ok": True, "revoked": True}
        assert not saved.exists()

    async with launch(6789) as after_logout:
        assert (await after_logout.get(auth + "/session")).json() == {"email": None}
        await after_logout.post(auth + "/login", json={"email": email, "password": "test password"})
        offline = True
        assert (await after_logout.post(auth + "/logout")).json() == {"ok": True, "revoked": False}
        assert not saved.exists()
