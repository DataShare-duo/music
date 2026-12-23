import json
from html import escape

import pytest

from music.core.errors import AppError
from music.providers import public


def fma_row(track_id):
    page = f"{public.FMA_ORIGIN}/music/artist/album/song{track_id}/"
    row = escape(
        json.dumps(
            {
                "id": track_id,
                "title": f"Song {track_id}",
                "url": page,
                "playbackUrl": f"/track/{track_id}/stream/",
            }
        ),
        quote=True,
    )
    return f'<div class="play-item" data-track-info="{row}"><span class="inline-flex items-center">01:34</span></div>'


def test_fma_paging_uses_real_twenty_track_pages(monkeypatch):
    requests = []

    def get(url, timeout, params):
        assert url == public.FMA_ORIGIN + "/search/"
        requests.append(params["page"])
        start = (params["page"] - 1) * public.FMA_PAGE_SIZE + 1
        return "".join(fma_row(number) for number in range(start, start + public.FMA_PAGE_SIZE))

    monkeypatch.setattr(public, "_metadata", get)
    provider = public.FreeMusicArchiveProvider(4)
    assert [track.source_track_id for track in provider.search_metadata("test", 5, 4)] == [
        "17",
        "18",
        "19",
        "20",
    ]
    next_page = provider.search_metadata("test", 6, 4)
    assert [track.source_track_id for track in next_page] == ["21", "22", "23", "24"]
    assert requests == [1, 2]
    assert next_page[0].duration == 94


def test_fma_resolves_only_original_public_page(monkeypatch):
    get = []

    def read(url, timeout):
        get.append(url)
        return fma_row(1) + fma_row(2)

    monkeypatch.setattr(public, "_metadata", read)
    provider = public.FreeMusicArchiveProvider(4)
    page = public.FMA_ORIGIN + "/music/artist/album/song2/"
    audio = provider.resolve_audio("2", page)
    assert (audio.url, audio.https_only) == (public.FMA_ORIGIN + "/track/2/stream/", True)
    with pytest.raises(AppError, match="平台未提供"):
        provider.resolve_audio("1", page)
    with pytest.raises(AppError, match="平台未提供"):
        provider.resolve_audio("2", "https://music.example/music/artist/album/song2/")
    assert get == [page, page]


def test_audius_uses_track_access_before_returning_the_stream(monkeypatch):
    payload = {"id": "mWB22", "title": "Ambient Snow", "duration": 509, "is_streamable": True}

    def read(url, timeout, params):
        assert params["app_name"] == "Tingjian"
        if url.endswith("/search"):
            assert params["offset"] == 4
            return json.dumps({"data": [payload]})
        return json.dumps({"data": payload})

    monkeypatch.setattr(public, "_metadata", read)
    provider = public.AudiusProvider(4)
    assert provider.search_metadata("ambient", 2, 4)[0].source_track_id == "mWB22"
    assert provider.resolve_audio("mWB22").url.endswith("/mWB22/stream?app_name=Tingjian")
    payload["is_stream_gated"] = True
    with pytest.raises(AppError, match="平台未提供"):
        provider.resolve_audio("mWB22")
