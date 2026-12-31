"""Copy recordings from a folder chosen in the Windows desktop app."""

import hashlib
import json
import math
import shutil
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import quote, urlsplit

import mutagen
import requests

from music.agent.catalog import AUDIO_TYPES, read_media
from music.api.downloads import PAGE_SIZE, download_name
from music.core.audio_probe import parse_duration
from music.providers.matching import canonical_title, duration_matches, singer_set, versions


@dataclass(frozen=True)
class Recording:
    source: str
    track_id: str
    title: str
    artist: str
    duration: float
    path: Path

    def listing(self):
        return {
            "source": self.source,
            "source_track_id": self.track_id,
            "title": self.title,
            "artist": self.artist,
            "duration": self.duration,
        }


def scan_library(root: Path) -> list[Recording]:
    if (root / "manifest.json").is_file():
        return [
            Recording(
                audio.entry.source,
                audio.entry.source_track_id,
                audio.entry.title,
                audio.entry.artist,
                audio.duration,
                audio.path,
            )
            for audio in read_media(root).values()
            if audio.duration > 0
        ]

    recordings = []
    for directory, _, filenames in root.walk():
        for filename in filenames:
            path = directory / filename
            audio_type = AUDIO_TYPES.get(path.suffix.lower())
            if not audio_type or path.is_symlink():
                continue
            try:
                duration = parse_duration(path, formats=audio_type[1])
                tags = mutagen.File(path, easy=True).tags or {}
            except (mutagen.MutagenError, OSError, AttributeError):
                continue
            title = next(iter(tags.get("title", ())), path.stem) or path.stem
            artist = ", ".join(str(value) for value in tags.get("artist", ()))
            track_id = hashlib.sha256(path.relative_to(root).as_posix().encode()).hexdigest()[:24]
            recordings.append(Recording("library", track_id, title, artist, duration, path))
    return recordings


@contextmanager
def atomic_output(target: Path):
    staging = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False) as output:
            staging = Path(output.name)
            yield output
        staging.replace(target)
    finally:
        if staging is not None:
            with suppress(OSError):
                staging.unlink(missing_ok=True)


class DesktopDownloads:
    def __init__(self, window, url: str, config: Path):
        self.window = window
        parsed = urlsplit(url)
        self.origin = parsed.netloc
        self.base_url = f"{parsed.scheme}://{parsed.netloc}"
        self.config = config
        self.root = None
        self.recordings: list[Recording] = []
        self.loaded = False
        self.lock = Lock()

    def _is_desktop(self):
        url = urlsplit(self.window.get_current_url() or "")
        return (
            url.scheme == "http" and url.netloc == self.origin and url.path in ("/", "/downloads")
        )

    def _set_library(self, root: Path, *, save: bool = False):
        if not root.is_dir():
            raise ValueError("Expected a directory")
        recordings = sorted(
            scan_library(root), key=lambda row: (row.title.casefold(), row.track_id)
        )
        if save:
            with atomic_output(self.config) as output:
                output.write(json.dumps(str(root), ensure_ascii=False).encode("utf-8"))
        self.root = root
        self.recordings = recordings

    def _load_library(self):
        if self.loaded:
            return
        self.loaded = True
        try:
            path = json.loads(self.config.read_text(encoding="utf-8"))
            root = Path(path).resolve(strict=True)
            self._set_library(root)
        except (ValueError, OSError, TypeError):
            return

    def _exists(self, recording: Recording):
        path = recording.path
        return (
            self.root
            and not path.is_symlink()
            and path.resolve().is_relative_to(self.root)
            and path.is_file()
        )

    def choose_download_library(self):
        if not self._is_desktop():
            return {"error": "请从听见桌面窗口操作"}
        from webview import FileDialog

        with self.lock:
            self._load_library()
            folders = self.window.create_file_dialog(
                FileDialog.FOLDER, directory=str(self.root or "")
            )
            if not folders:
                return {}
            try:
                root = Path(folders[0]).resolve(strict=True)
                self._set_library(root, save=True)
            except (ValueError, OSError):
                return {"error": "无法读取所选曲库，请检查目录和试听清单"}
        return {"saved": True}

    def local_downloads(self, page):
        if not self._is_desktop():
            return {"error": "请从听见桌面窗口操作"}
        if type(page) is not int or page < 1:
            return {"error": "页码无效"}
        with self.lock:
            self._load_library()
            start = (page - 1) * PAGE_SIZE
            entries = [row for row in self.recordings if row.path.is_file()]
            return {
                "configured": self.root is not None,
                "recordings": [row.listing() for row in entries[start : start + PAGE_SIZE]],
                "has_more": len(entries) > start + PAGE_SIZE,
            }

    def _find(self, source, track_id, title, artist, duration):
        for row in self.recordings:
            if (row.source, row.track_id) == (source, track_id) and self._exists(row):
                return row
        title_key = canonical_title(title)
        artists = singer_set(artist)
        if not title_key or not artists or "未知歌手" in artists:
            return None
        matches = [
            row
            for row in self.recordings
            if canonical_title(row.title) == title_key
            and singer_set(row.artist) == artists
            and versions(row.title) == versions(title)
            and (duration <= 0 or duration_matches(row.duration, duration))
            and self._exists(row)
        ]
        return matches[0] if len(matches) == 1 else None

    def _download_path(self, source, track_id) -> str:
        return (
            self.base_url
            + "/api/song-downloads/"
            + quote(str(source), safe="")
            + "/"
            + quote(str(track_id), safe="")
        )

    def _save_online(self, source, track_id):
        from webview import FileDialog

        try:
            info_response = requests.get(
                self._download_path(source, track_id) + "/info", timeout=(10, 20)
            )
        except requests.RequestException:
            return {"error": "本地下载服务未就绪，请稍后重试"}
        if info_response.status_code != 200:
            try:
                message = info_response.json().get("error", {}).get("message")
            except (ValueError, AttributeError):
                message = None
            return {"error": message or "这首歌暂无可下载文件"}
        try:
            file_name = info_response.json()["file_name"]
        except (ValueError, KeyError):
            return {"error": "下载文件信息无效"}
        targets = self.window.create_file_dialog(FileDialog.SAVE, save_filename=file_name)
        if not targets:
            return {}
        target = Path(targets[0])
        try:
            with requests.get(
                self._download_path(source, track_id), stream=True, timeout=(10, 120)
            ) as response:
                response.raise_for_status()
                with atomic_output(target) as output:
                    for chunk in response.iter_content(65536):
                        if chunk:
                            output.write(chunk)
        except requests.RequestException:
            return {"error": "下载失败，请稍后重试"}
        except OSError:
            return {"error": "无法保存文件，请检查目标目录和可用空间"}
        return {"saved": True}

    def save_local_song(self, source, track_id, title, artist, duration):
        if not self._is_desktop():
            return {"error": "请从听见桌面窗口操作"}
        from webview import FileDialog

        if not (
            all(isinstance(value, str) for value in (source, track_id, title, artist))
            and isinstance(duration, (int, float))
            and math.isfinite(duration)
        ):
            return {"error": "歌曲信息无效"}
        with self.lock:
            self._load_library()
            recording = self._find(source, track_id, title, artist, duration)
            if recording is None:
                return self._save_online(source, track_id)
            name = download_name(recording.title, recording.artist, recording.path.suffix)
            targets = self.window.create_file_dialog(FileDialog.SAVE, save_filename=name)
            if not targets:
                return {}
            target = Path(targets[0])
            try:
                if not self._exists(recording):
                    return {"error": "本地文件已移除，请刷新曲库"}
                if target.resolve() != recording.path.resolve():
                    with recording.path.open("rb") as audio, atomic_output(target) as output:
                        shutil.copyfileobj(audio, output)
            except OSError:
                return {"error": "无法保存文件，请检查目标目录和可用空间"}
        return {"saved": True}
