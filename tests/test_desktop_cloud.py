from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from music.api import desktop_cloud
from music.core.errors import AppError, error_handler


async def test_desktop_cloud_account_uses_the_public_service(monkeypatch):
    captured = []

    async def upstream(request):
        captured.append(request)
        return httpx.Response(200, json={"data": {"active": True}})

    def cloud_client(**kwargs):
        assert not kwargs["follow_redirects"]
        return httpx.AsyncClient(transport=httpx.MockTransport(upstream), **kwargs)

    monkeypatch.setattr(
        desktop_cloud,
        "httpx",
        SimpleNamespace(AsyncClient=cloud_client, RequestError=httpx.RequestError),
    )
    app = FastAPI()
    app.add_exception_handler(AppError, error_handler)
    app.include_router(desktop_cloud.router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:1234"
    ) as client:
        response = await client.post(
            "/api/mobile/v1/personal",
            json={"action": "profile.get"},
            headers={"Authorization": "Bearer fixture", "Origin": "http://127.0.0.1:1234"},
        )
        assert response.json()["data"]["active"]
        assert str(captured[0].url) == "https://music-share.bot.cd/api/mobile/v1/personal"
        assert captured[0].headers["Authorization"] == "Bearer fixture"
        response = await client.post(
            "/api/mobile/v1/auth/register", json={}, headers={"Origin": "https://example.com"}
        )
        assert response.status_code == 403 and len(captured) == 1
