#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
social_dl.py — Instagram + TikTok downloader core for Telegram bots.

Ek hi file hai. Ise apne bot folder me copy karo aur framework example
(examples/ folder) ke hisaab se handler add karo.

Dependencies:
    pip install -U yt-dlp
    pip install -U instaloader          # Instagram photos / carousels ke liye
    pip install -U gallery-dl           # TikTok photo posts ke liye
    pip install "curl_cffi<0.17"        # optional, TikTok anti-bot ke liye
    apt install ffmpeg                  # merge + music extraction ke liye

Environment variables (sab optional):
    SOCIAL_DL_DIR            temp download folder       (default: downloads/social)
    SOCIAL_DL_MAX_MB         max file size in MB        (default: 50)
                             50  = normal Bot API
                             1900 = Pyrogram/Telethon userbot
    SOCIAL_DL_TIMEOUT        total timeout seconds      (default: 180)
    SOCIAL_DL_CONCURRENCY    parallel downloads         (default: 2)
    SOCIAL_DL_MAX_ITEMS      carousel max items         (default: 10)
    SOCIAL_DL_COOKIES        common cookies.txt path (fallback)
    SOCIAL_DL_IG_COOKIES     Instagram cookies.txt
    SOCIAL_DL_TT_COOKIES     TikTok cookies.txt
    SOCIAL_DL_PROXY          http://user:pass@host:port
    SOCIAL_DL_IMPERSONATE    chrome (default) | none
    SOCIAL_DL_IG_USERNAME    Instaloader session username
    SOCIAL_DL_IG_SESSION     Instaloader session file path
    SOCIAL_DL_SEND_MUSIC     post ka music/audio bhi bhejo (default: 1)

Test:
    python3 social_dl.py "https://www.instagram.com/reel/..."
    python3 social_dl.py "https://vm.tiktok.com/..."
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import http.cookiejar
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener, urlopen

LOG = logging.getLogger("social_dl")
LOG.addHandler(logging.NullHandler())

VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac"}
MEDIA_EXTS = VIDEO_EXTS | PHOTO_EXTS
_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/wav": ".wav",
    "application/octet-stream": None,
}

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# scheme optional hai, kyunki Telegram text me kabhi kabhi bina https:// ke link hota hai
_URL_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9@._/-])"
    r"(?:https?://)?"
    r"(?:www\.|m\.|vm\.|vt\.)?"
    r"(?:instagram\.com|instagr\.am|tiktok\.com)"
    r"/[^\s<>\"']+"
)

_IG_SHORTCODE_RE = re.compile(
    r"(?i)(?:instagram\.com|instagr\.am)/(?:[^/?#]+/)*(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)"
)

_IG_HOSTS = {"instagram.com", "instagr.am"}
_TT_HOSTS = {"tiktok.com"}

_IG_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


class DownloadError(Exception):
    """Bot ko friendly message dikhane ke liye typed error."""

    def __init__(self, code: str, user_message: str, detail: str = ""):
        super().__init__(f"[{code}] {user_message}" + (f" ({detail})" if detail else ""))
        self.code = code
        self.user_message = user_message
        self.detail = detail


@dataclass
class MediaFile:
    path: Path
    kind: str  # "video", "photo" or "audio"
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    title: Optional[str] = None
    artist: Optional[str] = None


@dataclass
class DownloadResult:
    platform: str
    source_url: str
    files: List[MediaFile] = field(default_factory=list)
    title: str = ""
    caption: str = ""
    author: str = ""
    workdir: Optional[Path] = None
    music: Optional[MediaFile] = None

    def cleanup(self) -> None:
        """Send karne ke baad temp files delete karo."""
        if self.workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)

    def make_caption(self, limit: int = 1024) -> str:
        text = (self.caption or self.title or "").strip()
        # caption bahut lamba ho to trim
        if len(text) > 700:
            text = text[:697].rstrip() + "..."
        lines = []
        if text:
            lines.append(text)
        if self.author:
            lines.append(f"Author: {self.author}")
        platform_name = {"tiktok": "TikTok", "instagram": "Instagram"}.get(
            self.platform, self.platform.title()
        )
        lines.append(f"Via {platform_name}")
        return "\n\n".join(lines)[:limit]


def detect_platform(url: str) -> Optional[str]:
    """Sirf instagram.com / tiktok.com (aur unke subdomains) allow karta hai."""
    try:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if host in _IG_HOSTS or host.endswith(".instagram.com") or host.endswith(".instagr.am"):
        return "instagram"
    if host in _TT_HOSTS or host.endswith(".tiktok.com"):
        return "tiktok"
    return None


def instagram_shortcode(url: str) -> Optional[str]:
    match = _IG_SHORTCODE_RE.search(url)
    return match.group(1) if match else None


def is_supported_content_url(url: str) -> bool:
    """Profile/live/stories links ignore karo; sirf post/video links allow karo."""
    platform = detect_platform(url)
    if platform == "instagram":
        if "/reels/audio/" in url.lower():
            return False
        return instagram_shortcode(url) is not None
    if platform == "tiktok":
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host in {"vm.tiktok.com", "vt.tiktok.com"}:
            return True
        path = parsed.path.lower()
        return "/video/" in path or "/photo/" in path or path.startswith("/t/") or path.startswith("/v/")
    return False


def _clean_url(raw: str) -> str:
    url = raw.strip().strip("<>\"'")
    # Telegram links ke aage/peeche common punctuation hatao
    while url and url[-1] in ".,;:!?)]}'\"":
        url = url[:-1]
    if not re.match(r"(?i)^https?://", url):
        url = "https://" + url
    return url


def extract_social_links(text: Optional[str]) -> List[str]:
    """Message text me se saare valid Instagram/TikTok links nikaalo (deduped)."""
    if not text:
        return []
    found: List[str] = []
    seen = set()
    for match in _URL_RE.finditer(text):
        url = _clean_url(match.group(0))
        if not is_supported_content_url(url):
            continue
        key = url.lower().rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        found.append(url)
    return found


def has_social_link(text: Optional[str]) -> bool:
    return bool(extract_social_links(text))


def format_error(exc: BaseException) -> str:
    """Exception ko user-facing message me badlo."""
    if isinstance(exc, DownloadError):
        return exc.user_message
    return "Download failed. Please try again later."


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float, minimum: float = 1.0) -> float:
    try:
        return max(minimum, float(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


def _run_blocking(func, *args):
    loop = asyncio.get_running_loop()
    return loop.run_in_executor(None, functools.partial(func, *args))


def _message_for(code: str, platform: str, max_mb: float) -> str:
    p = {"tiktok": "TikTok", "instagram": "Instagram"}.get(platform, platform.title())
    max_label = (
        f"{max_mb:.0f}" if max_mb >= 10 else f"{max_mb:.1f}".rstrip("0").rstrip(".")
    )
    messages = {
        "login_required": (
            "This post is private or requires login.\n"
            "Bot owner: add cookies.txt (see README)."
        ),
        "ip_blocked": (
            f"{p} is blocking this server's IP address.\n"
            "Cookies or a proxy are required."
        ),
        "too_large": (
            f"File is larger than {max_label} MB.\n"
            "Telegram Bot API limit is 50 MB (up to 2 GB with a userbot)."
        ),
        "timeout": "Download timed out. Please try again later.",
        "unavailable": "This video/post is unavailable (deleted, private, or region-blocked).",
        "unsupported": "Only public Instagram and TikTok post links are supported.",
        "no_media": "No downloadable video/photo found in this link.",
        "dependency": "Downloader dependency is missing on the bot (install yt-dlp/instaloader).",
        "failed": "Download failed. If the link is public, please try again.",
    }
    return messages.get(code, messages["failed"])


def _error(code: str, platform: str, max_mb: float, detail: str = "") -> DownloadError:
    return DownloadError(code, _message_for(code, platform, max_mb), detail=detail)


def _classify_exception(exc: BaseException, platform: str, max_mb: float) -> DownloadError:
    if isinstance(exc, DownloadError):
        return exc
    text = str(exc).lower()
    if platform == "tiktok" and ("tiktok.com/?_r=1" in text or "unsupported url" in text):
        return DownloadError(
            "unavailable",
            "TikTok short link could not be resolved (expired or server IP blocked).\n"
            "Copy the full video link from the share menu; "
            "if it still fails, add cookies/proxy.",
            detail=str(exc)[:500],
        )
    if "ip address is blocked" in text or "blocked from accessing" in text:
        code = "ip_blocked"
    elif (
        "login required" in text
        or "login_required" in text
        or "redirected to login" in text
        or "private" in text
        or "not available" in text
        or "401" in text
        or "403" in text
        or "forbidden" in text
    ):
        code = "login_required"
    elif "max-filesize" in text or "max_filesize" in text or "larger than" in text or "too large" in text:
        code = "too_large"
    elif "timed out" in text or "timeout" in text:
        code = "timeout"
    elif "unsupported url" in text or "no suitable extractor" in text:
        code = "unsupported"
    elif "no video formats" in text or "no formats" in text or "no media" in text:
        code = "no_media"
    elif "404" in text or "not found" in text or "unavailable" in text:
        code = "unavailable"
    else:
        code = "failed"
    return _error(code, platform, max_mb, detail=str(exc)[:500])


def _best_error(errors: Sequence[DownloadError], platform: str, max_mb: float) -> DownloadError:
    priority = {
        "login_required": 60,
        "ip_blocked": 50,
        "too_large": 40,
        "timeout": 30,
        "no_media": 20,
        "unavailable": 10,
        "unsupported": 5,
        "failed": 0,
        "dependency": 25,
    }
    ordered = sorted(errors, key=lambda e: priority.get(e.code, 0), reverse=True)
    best = ordered[0] if ordered else _error("failed", platform, max_mb)
    detail = " | ".join(f"{e.code}: {e.detail or e.user_message}" for e in errors)
    return DownloadError(best.code, _message_for(best.code, platform, max_mb), detail=detail)


def _import_ytdlp():
    try:
        import yt_dlp  # type: ignore
    except ImportError as exc:
        raise DownloadError(
            "dependency",
            "yt-dlp is not installed. Run `pip install -U yt-dlp` on the bot VPS.",
            detail=str(exc),
        )
    return yt_dlp


def _import_instaloader():
    try:
        import instaloader  # type: ignore
    except ImportError as exc:
        raise DownloadError(
            "dependency",
            "instaloader is not installed. For photos, run `pip install -U instaloader` on the bot VPS.",
            detail=str(exc),
        )
    return instaloader


def _gallery_dl_command() -> List[str]:
    try:
        import gallery_dl  # type: ignore  # noqa: F401
    except ImportError as exc:
        raise DownloadError(
            "dependency",
            "gallery-dl is not installed. For TikTok photo posts, run `pip install -U gallery-dl` on the bot VPS.",
            detail=str(exc),
        )
    return [sys.executable, "-m", "gallery_dl"]


def _load_netscape_cookies(loader, cookies_path: Path) -> None:
    """yt-dlp wali cookies.txt ko Instaloader session me daal do."""
    jar = http.cookiejar.MozillaCookieJar(str(cookies_path))
    jar.load(ignore_discard=True, ignore_expires=True)
    session = loader.context._session  # requests.Session
    for cookie in jar:
        try:
            session.cookies.set(
                cookie.name,
                cookie.value,
                domain=cookie.domain,
                path=cookie.path or "/",
            )
        except Exception:
            session.cookies.set(cookie.name, cookie.value)


def _open_url(url: str, proxy: Optional[str], timeout: float):
    headers = {
        "User-Agent": _UA,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.instagram.com/",
    }
    request = Request(url, headers=headers)
    if proxy:
        opener = build_opener(ProxyHandler({"http": proxy, "https": proxy}))
        return opener.open(request, timeout=timeout)
    return urlopen(request, timeout=timeout)


def _prepare_photo(path: Path) -> Path:
    """Telegram photo upload JPEG/PNG hi leta hai; webp etc. ko jpg me convert karo."""
    if path.suffix.lower() in {".jpg", ".jpeg", ".png"}:
        return path

    target = path.with_suffix(".jpg")
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as image:
            image.convert("RGB").save(target, "JPEG", quality=92)
        if target.exists() and target.stat().st_size > 0:
            path.unlink(missing_ok=True)
            return target
    except Exception as exc:
        LOG.debug("Pillow photo convert failed (%s): %s", path, exc)
        target.unlink(missing_ok=True)

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", str(path),
                 "-frames:v", "1", "-q:v", "2", str(target)],
                check=True,
                timeout=45,
            )
            if target.exists() and target.stat().st_size > 0:
                path.unlink(missing_ok=True)
                return target
        except Exception as exc:
            LOG.debug("ffmpeg photo convert failed (%s): %s", path, exc)
            target.unlink(missing_ok=True)

    return path


def _probe_duration(path: Path) -> Optional[float]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        value = result.stdout.strip()
        return float(value) if value else None
    except Exception:
        return None


def _extract_audio(
    video_path: Path,
    dest_base: Path,
    max_bytes: int,
    timeout: float,
) -> Optional[Path]:
    """Video se audio track nikaalo (m4a copy, warna mp3 encode)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        LOG.warning("ffmpeg not found; cannot extract audio from %s", video_path)
        return None

    candidates = [
        (".m4a", ["-c:a", "copy"]),
        (".mp3", ["-c:a", "libmp3lame", "-q:a", "2"]),
    ]
    for extension, codec_args in candidates:
        target = dest_base.with_suffix(extension)
        try:
            subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", str(video_path),
                 "-vn", *codec_args, str(target)],
                check=True,
                timeout=min(180.0, max(30.0, timeout)),
            )
            if target.exists() and 0 < target.stat().st_size <= max_bytes:
                return target
            target.unlink(missing_ok=True)
        except Exception as exc:
            LOG.debug("Audio extract failed (%s, %s): %s", video_path, extension, exc)
            target.unlink(missing_ok=True)
    return None


def _download_media(
    url: str,
    dest_base: Path,
    kind: str,
    max_bytes: int,
    proxy: Optional[str],
    timeout: float,
) -> Path:
    """Instagram CDN se direct file download karta hai (streaming + size cap)."""
    part = Path(str(dest_base) + ".part")
    total = 0
    try:
        with _open_url(url, proxy, timeout) as response:
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if content_type.startswith("text/") or "json" in content_type or "html" in content_type:
                raise DownloadError(
                    "login_required",
                    _message_for("login_required", "instagram", max_bytes / 1024 / 1024),
                    detail=f"CDN returned {content_type}",
                )

            length = response.headers.get("Content-Length")
            if length:
                try:
                    if int(length) > max_bytes:
                        raise DownloadError(
                            "too_large",
                            _message_for("too_large", "instagram", max_bytes / 1024 / 1024),
                            detail=f"Content-Length={length}",
                        )
                except ValueError:
                    pass

            with open(part, "wb") as file_handle:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise DownloadError(
                            "too_large",
                            _message_for("too_large", "instagram", max_bytes / 1024 / 1024),
                            detail=f"Downloaded more than {max_bytes} bytes",
                        )
                    file_handle.write(chunk)

        extension = _CONTENT_TYPE_EXT.get(content_type)
        if not extension:
            guessed = Path(urlparse(url).path).suffix.lower()
            if guessed in MEDIA_EXTS or guessed in AUDIO_EXTS:
                extension = guessed
            elif kind == "video":
                extension = ".mp4"
            elif kind == "audio":
                extension = ".mp3"
            else:
                extension = ".jpg"
        final = dest_base.with_suffix(extension)
        part.replace(final)
        if kind == "photo":
            final = _prepare_photo(final)
        return final
    except Exception:
        part.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------------------
# Main downloader
# ---------------------------------------------------------------------------


class SocialDownloader:
    def __init__(
        self,
        download_dir: Optional[str] = None,
        max_size_mb: Optional[float] = None,
        timeout: Optional[float] = None,
        concurrency: Optional[int] = None,
        max_items: Optional[int] = None,
        cookies: Optional[str] = None,
        proxy: Optional[str] = None,
        impersonate: Optional[str] = None,
    ):
        self.download_dir = Path(
            download_dir or os.getenv("SOCIAL_DL_DIR", "downloads/social")
        ).expanduser()
        self.download_dir.mkdir(parents=True, exist_ok=True)

        self.max_size_mb = float(max_size_mb) if max_size_mb is not None else _env_float("SOCIAL_DL_MAX_MB", 50.0)
        self.max_bytes = int(self.max_size_mb * 1024 * 1024)
        self.timeout = float(timeout) if timeout is not None else _env_float("SOCIAL_DL_TIMEOUT", 180.0)
        self.concurrency = int(concurrency) if concurrency is not None else _env_int("SOCIAL_DL_CONCURRENCY", 2)
        self.max_items = int(max_items) if max_items is not None else _env_int("SOCIAL_DL_MAX_ITEMS", 10)

        cookies_path = cookies or os.getenv("SOCIAL_DL_COOKIES", "")
        common_cookies = Path(cookies_path).expanduser() if cookies_path else None
        ig_cookies_path = os.getenv("SOCIAL_DL_IG_COOKIES", "").strip()
        tt_cookies_path = os.getenv("SOCIAL_DL_TT_COOKIES", "").strip()
        self.ig_cookies = Path(ig_cookies_path).expanduser() if ig_cookies_path else common_cookies
        self.tt_cookies = Path(tt_cookies_path).expanduser() if tt_cookies_path else common_cookies
        self.proxy = proxy if proxy is not None else (os.getenv("SOCIAL_DL_PROXY") or None)

        impersonate_value = (
            impersonate if impersonate is not None else os.getenv("SOCIAL_DL_IMPERSONATE", "chrome")
        )
        impersonate_value = (impersonate_value or "").strip().lower()
        self.impersonate = None if impersonate_value in {"", "none", "off", "0", "false"} else impersonate_value

        self.ig_username = (os.getenv("SOCIAL_DL_IG_USERNAME") or "").strip()
        ig_session = (os.getenv("SOCIAL_DL_IG_SESSION") or "").strip()
        self.ig_session = Path(ig_session).expanduser() if ig_session else None

        self.send_music = (os.getenv("SOCIAL_DL_SEND_MUSIC", "1") or "1").strip().lower() not in {
            "0", "false", "no", "off",
        }

        self._sem: Optional[asyncio.Semaphore] = None
        self._ig_loader = None
        self._last_cleanup = 0.0

    # -- public API ---------------------------------------------------------

    async def download(self, url: str) -> DownloadResult:
        """URL se media download karo. Returned result ke saath cleanup() zaroor karo."""
        url = _clean_url(url)
        platform = detect_platform(url)
        if not platform or not is_supported_content_url(url):
            raise _error("unsupported", "unknown", self.max_size_mb)

        self._maybe_cleanup()
        workdir = self.download_dir / f"{platform}_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        workdir.mkdir(parents=True, exist_ok=True)

        if self._sem is None:
            self._sem = asyncio.Semaphore(self.concurrency)

        await self._sem.acquire()
        try:
            result = await asyncio.wait_for(
                _run_blocking(self._download_sync, platform, url, workdir),
                timeout=self.timeout,
            )
            return result
        except asyncio.TimeoutError as exc:
            shutil.rmtree(workdir, ignore_errors=True)
            raise _error("timeout", platform, self.max_size_mb, detail=str(exc)) from exc
        except DownloadError:
            shutil.rmtree(workdir, ignore_errors=True)
            raise
        except Exception as exc:
            shutil.rmtree(workdir, ignore_errors=True)
            raise _classify_exception(exc, platform, self.max_size_mb) from exc
        finally:
            self._sem.release()

    # -- sync internals -----------------------------------------------------

    def _download_sync(self, platform: str, url: str, workdir: Path) -> DownloadResult:
        if platform == "tiktok":
            return self._tiktok_sync(url, workdir)
        return self._instagram_sync(url, workdir)

    def _tiktok_sync(self, url: str, workdir: Path) -> DownloadResult:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.lower()
        is_short = host in {"vm.tiktok.com", "vt.tiktok.com"} or path.startswith("/t/") or path.startswith("/v/")

        if is_short:
            resolved = self._resolve_tiktok_short(url)
            url = resolved
            path = urlparse(url).path.lower()

        if "/photo/" in path:
            return self._tiktok_photos_sync(url, workdir)

        result = self._ytdlp_sync(url, workdir, platform="tiktok", playlist=False)
        return self._attach_tiktok_music(url, result)

    def _resolve_tiktok_short(self, url: str) -> str:
        headers = {
            "User-Agent": _UA,
            "Accept-Language": "en-US,en;q=0.9",
        }
        request = Request(url, headers=headers, method="HEAD")
        opener = build_opener(ProxyHandler({"http": self.proxy, "https": self.proxy})) if self.proxy else None
        try:
            response = opener.open(request, timeout=min(30.0, self.timeout)) if opener else urlopen(request, timeout=min(30.0, self.timeout))
            final_url = response.geturl()
        except Exception as exc:
            raise _error("unavailable", "tiktok", self.max_size_mb, detail=str(exc)[:300]) from exc

        parsed = urlparse(final_url)
        final_path = parsed.path.lower()
        if "/video/" not in final_path and "/photo/" not in final_path:
            raise DownloadError(
                "unavailable",
                "TikTok short link could not be resolved (expired or server IP blocked).\n"
                "Copy the full video link from the share menu; "
                "if it still fails, add cookies/proxy.",
                detail=f"Resolved to {final_url}",
            )
        return final_url

    def _tiktok_photos_sync(self, url: str, workdir: Path) -> DownloadResult:
        cmd = _gallery_dl_command()
        try:
            process = subprocess.run(
                cmd + ["--simulate", "-j", url],
                capture_output=True,
                text=True,
                timeout=min(120.0, self.timeout),
            )
        except subprocess.TimeoutExpired as exc:
            raise _error("timeout", "tiktok", self.max_size_mb, detail=str(exc)) from exc

        if process.returncode != 0:
            # Partial output ho sakta hai; pehle JSON parse try karo.
            try:
                entries = json.loads(process.stdout)
            except Exception:
                raise _classify_exception(
                    Exception((process.stderr or process.stdout or "gallery-dl failed")[-800:]),
                    "tiktok",
                    self.max_size_mb,
                )
        else:
            try:
                entries = json.loads(process.stdout)
            except Exception as exc:
                raise _error("failed", "tiktok", self.max_size_mb, detail=f"gallery-dl JSON parse: {exc}") from exc

        metadata = None
        for entry in entries:
            if not isinstance(entry, list) or not entry:
                continue
            candidate = entry[-1] if isinstance(entry[-1], dict) else None
            if candidate and candidate.get("imagePost", {}).get("images"):
                metadata = candidate
                break

        if not metadata:
            raise _error(
                "no_media",
                "tiktok",
                self.max_size_mb,
                detail="gallery-dl returned no photo post data",
            )

        post = metadata["imagePost"]
        images = post.get("images") or []
        author = (metadata.get("author") or {}).get("uniqueId") or ""
        caption = str(metadata.get("desc") or post.get("title") or "").strip()
        post_id = str(metadata.get("id") or urlparse(url).path.rstrip("/").split("/")[-1] or "tiktok")

        files: List[MediaFile] = []
        item_errors: List[DownloadError] = []
        for index, image in enumerate(images[: self.max_items], start=1):
            url_list = (image.get("imageURL") or {}).get("urlList") or []
            if not url_list:
                continue
            try:
                path = _download_media(
                    url_list[0],
                    workdir / f"{post_id}_{index:02d}",
                    "photo",
                    self.max_bytes,
                    self.proxy,
                    min(60.0, self.timeout),
                )
            except Exception as exc:
                classified = _classify_exception(exc, "tiktok", self.max_size_mb)
                item_errors.append(classified)
                LOG.warning("TikTok photo %s failed: %s", index, classified)
                continue

            files.append(
                MediaFile(
                    path=path,
                    kind="photo",
                    width=image.get("imageWidth"),
                    height=image.get("imageHeight"),
                )
            )

        if not files:
            if item_errors:
                raise _best_error(item_errors, "tiktok", self.max_size_mb)
            raise _error("no_media", "tiktok", self.max_size_mb)

        result = DownloadResult(
            platform="tiktok",
            source_url=url,
            files=files,
            caption=caption,
            author=author,
            workdir=workdir,
        )

        if self.send_music:
            try:
                result.music = self._music_from_metadata(metadata, workdir)
            except Exception as exc:
                LOG.warning("TikTok photo music failed: %s", exc)

        return result

    def _fetch_gallery_dl_metadata(self, url: str) -> Optional[dict]:
        cmd = _gallery_dl_command()
        process = subprocess.run(
            cmd + ["--simulate", "-j", url],
            capture_output=True,
            text=True,
            timeout=min(120.0, self.timeout),
        )
        try:
            entries = json.loads(process.stdout)
        except Exception:
            return None

        for entry in entries:
            if not isinstance(entry, list) or not entry:
                continue
            candidate = entry[-1] if isinstance(entry[-1], dict) else None
            if candidate and (candidate.get("music") or candidate.get("imagePost")):
                return candidate
        return None

    def _music_from_metadata(self, metadata: dict, workdir: Path) -> Optional[MediaFile]:
        music = metadata.get("music") or {}
        play_url = music.get("playUrl")
        if not play_url:
            return None

        try:
            path = _download_media(
                play_url,
                workdir / "music",
                "audio",
                self.max_bytes,
                self.proxy,
                min(60.0, self.timeout),
            )
        except Exception as exc:
            LOG.warning("TikTok music download failed: %s", exc)
            return None

        # TikTok music URL video/mp4 content-type deta hai, isliye file .mp4
        # ban jaati hai. Telegram audio ke liye audio-only container me remux
        # karo (m4a copy, zaroorat pade to mp3).
        if path.suffix.lower() not in AUDIO_EXTS:
            normalized = _extract_audio(
                path,
                workdir / "music_track",
                self.max_bytes,
                self.timeout,
            )
            if normalized:
                path = normalized

        duration = None
        try:
            duration = float(music.get("duration")) if music.get("duration") else None
        except (TypeError, ValueError):
            duration = None
        if not duration:
            duration = _probe_duration(path)

        return MediaFile(
            path=path,
            kind="audio",
            duration=duration,
            title=(music.get("title") or None),
            artist=(music.get("authorName") or None),
        )

    def _attach_tiktok_music(self, url: str, result: DownloadResult) -> DownloadResult:
        if not self.send_music or result.workdir is None:
            return result

        try:
            metadata = self._fetch_gallery_dl_metadata(url)
            if metadata:
                music = self._music_from_metadata(metadata, result.workdir)
                if music:
                    result.music = music
                    return result
        except Exception as exc:
            LOG.info("TikTok music metadata failed for %s: %s", url, exc)

        # Fallback: video ke audio track ko alag file bana do.
        video = next((item for item in result.files if item.kind == "video"), None)
        if video:
            path = _extract_audio(
                video.path,
                result.workdir / "music",
                self.max_bytes,
                self.timeout,
            )
            if path:
                result.music = MediaFile(
                    path=path,
                    kind="audio",
                    duration=_probe_duration(path),
                    title=result.title or None,
                    artist=result.author or None,
                )
        return result

    def _instagram_sync(self, url: str, workdir: Path) -> DownloadResult:
        shortcode = instagram_shortcode(url)
        if not shortcode:
            # Profile / explore / stories links ko accidentally bulk-download
            # na karein. Sirf post, reel aur tv links support karte hain.
            raise DownloadError(
                "unsupported",
                "Only Instagram post/reel/tv and TikTok video links are supported.",
                detail="Not a /p/, /reel/ or /tv/ post URL",
            )

        errors: List[DownloadError] = []
        try:
            result = self._instagram_via_instaloader(shortcode, url, workdir)
            return result
        except Exception as exc:
            classified = _classify_exception(exc, "instagram", self.max_size_mb)
            errors.append(classified)
            LOG.info("Instaloader failed for %s: %s", url, classified)

        try:
            result = self._ytdlp_sync(url, workdir, platform="instagram", playlist=True)
            return self._attach_instagram_music(result)
        except Exception as exc:
            errors.append(_classify_exception(exc, "instagram", self.max_size_mb))

        raise _best_error(errors, "instagram", self.max_size_mb)

    def _attach_instagram_music(
        self,
        result: DownloadResult,
        title: str = "",
        artist: str = "",
    ) -> DownloadResult:
        """Reel/video ke audio track ko alag music file bana kar result me lagao."""
        if not self.send_music or result.workdir is None:
            return result

        video = next((item for item in result.files if item.kind == "video"), None)
        if video is None:
            return result

        path = _extract_audio(
            video.path,
            result.workdir / "music",
            self.max_bytes,
            self.timeout,
        )
        if path:
            result.music = MediaFile(
                path=path,
                kind="audio",
                duration=_probe_duration(path),
                title=title or None,
                artist=artist or None,
            )
        return result

    def _instagram_via_instaloader(self, shortcode: str, url: str, workdir: Path) -> DownloadResult:
        instaloader = _import_instaloader()
        loader = self._get_ig_loader(instaloader)

        # Metadata + media URLs ek lock ke andar, kyunki Instaloader context
        # thread-safe nahi hai. Actual file downloads lock ke bahar hote hain.
        with _IG_LOCK:
            post = instaloader.Post.from_shortcode(loader.context, shortcode)
            author = getattr(post, "owner_username", "") or ""
            caption = getattr(post, "caption", "") or ""
            node = getattr(post, "_node", {}) or {}
            clips = node.get("clips_metadata") or {}
            music_asset = (clips.get("music_info") or {}).get("music_asset_info") or {}
            music_title = str(music_asset.get("title") or "")
            music_artist = str(music_asset.get("display_artist") or "")
            items = []

            if getattr(post, "typename", "") == "GraphSidecar":
                for node in post.get_sidecar_nodes():
                    if getattr(node, "is_video", False) and getattr(node, "video_url", None):
                        items.append(
                            {
                                "kind": "video",
                                "url": node.video_url,
                                "width": _dimension(node, "width"),
                                "height": _dimension(node, "height"),
                                "duration": None,
                            }
                        )
                    elif getattr(node, "display_url", None):
                        items.append(
                            {
                                "kind": "photo",
                                "url": node.display_url,
                                "width": _dimension(node, "width"),
                                "height": _dimension(node, "height"),
                                "duration": None,
                            }
                        )
            elif getattr(post, "is_video", False) and getattr(post, "video_url", None):
                items.append(
                    {
                        "kind": "video",
                        "url": post.video_url,
                        "width": _dimension(post, "width"),
                        "height": _dimension(post, "height"),
                        "duration": getattr(post, "video_duration", None),
                    }
                )
            elif getattr(post, "url", None):
                items.append(
                    {
                        "kind": "photo",
                        "url": post.url,
                        "width": _dimension(post, "width"),
                        "height": _dimension(post, "height"),
                        "duration": None,
                    }
                )

        if not items:
            raise _error("no_media", "instagram", self.max_size_mb, detail="Instaloader returned no media")

        files: List[MediaFile] = []
        item_errors: List[DownloadError] = []
        for index, item in enumerate(items[: self.max_items], start=1):
            try:
                path = _download_media(
                    item["url"],
                    workdir / f"{shortcode}_{index:02d}",
                    item["kind"],
                    self.max_bytes,
                    self.proxy,
                    min(60.0, self.timeout),
                )
            except Exception as exc:
                classified = _classify_exception(exc, "instagram", self.max_size_mb)
                item_errors.append(classified)
                LOG.warning("Instagram item %s failed: %s", index, classified)
                continue

            files.append(
                MediaFile(
                    path=path,
                    kind=item["kind"],
                    width=item["width"],
                    height=item["height"],
                    duration=item["duration"] if item["kind"] == "video" else None,
                )
            )

        if not files:
            if item_errors:
                raise _best_error(item_errors, "instagram", self.max_size_mb)
            raise _error("no_media", "instagram", self.max_size_mb)

        result = DownloadResult(
            platform="instagram",
            source_url=url,
            files=files,
            caption=caption,
            author=author,
            workdir=workdir,
        )
        return self._attach_instagram_music(
            result,
            title=music_title,
            artist=music_artist or author,
        )

    def _get_ig_loader(self, instaloader):
        if self._ig_loader is not None:
            return self._ig_loader

        loader = instaloader.Instaloader(
            quiet=True,
            download_pictures=False,
            download_videos=False,
            download_video_thumbnails=False,
            save_metadata=False,
            compress_json=False,
            request_timeout=min(60.0, self.timeout),
            max_connection_attempts=2,
            iphone_support=False,
        )

        if self.proxy:
            try:
                loader.context._session.proxies.update({"http": self.proxy, "https": self.proxy})
            except Exception as exc:
                LOG.warning("Failed to set Instaloader proxy: %s", exc)

        if self.ig_username and self.ig_session and self.ig_session.exists():
            try:
                loader.load_session_from_file(self.ig_username, str(self.ig_session))
                LOG.info("Instaloader session loaded for @%s", self.ig_username)
            except Exception as exc:
                LOG.warning("Instaloader session load failed: %s", exc)
        elif self.ig_cookies and self.ig_cookies.exists():
            try:
                _load_netscape_cookies(loader, self.ig_cookies)
                LOG.info("Instaloader cookies loaded from %s", self.ig_cookies)
            except Exception as exc:
                LOG.warning("Instaloader cookies load failed: %s", exc)

        self._ig_loader = loader
        return loader

    def _ytdlp_sync(self, url: str, workdir: Path, platform: str, playlist: bool) -> DownloadResult:
        yt_dlp = _import_ytdlp()
        options = self._ytdlp_options(workdir, platform, playlist)

        try:
            info = self._run_ytdlp(yt_dlp, options, url)
        except Exception as exc:
            raise _classify_exception(exc, platform, self.max_size_mb) from exc

        files = _collect_media(workdir, self.max_items)
        if not files:
            if _info_exceeds_max(info, self.max_bytes):
                raise _error("too_large", platform, self.max_size_mb, detail="yt-dlp max-filesize skipped the download")
            raise _error(
                "no_media",
                platform,
                self.max_size_mb,
                detail="yt-dlp did not produce any media file (maybe max file size or unsupported post type)",
            )

        metadata = _pick_metadata(info)
        return DownloadResult(
            platform=platform,
            source_url=url,
            files=files,
            title=metadata["title"],
            caption=metadata["caption"],
            author=metadata["author"],
            workdir=workdir,
        )

    def _ytdlp_options(self, workdir: Path, platform: str, playlist: bool) -> dict:
        ffmpeg_available = shutil.which("ffmpeg") is not None
        options = {
            "outtmpl": str(workdir / "%(id)s_%(autonumber)02d.%(ext)s"),
            "format": "bv*+ba/b" if ffmpeg_available else "b[ext=mp4]/b",
            "merge_output_format": "mp4",
            "noplaylist": not playlist,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "no_color": True,
            "retries": 3,
            "fragment_retries": 3,
            "extractor_retries": 2,
            "file_access_retries": 2,
            "socket_timeout": min(30.0, self.timeout),
            "max_filesize": self.max_bytes,
            "overwrites": True,
            "restrictfilenames": True,
            "cachedir": False,
            "geo_bypass": True,
            "http_headers": {
                "User-Agent": _UA,
                "Accept-Language": "en-US,en;q=0.9",
            },
        }

        if playlist:
            options["max_downloads"] = self.max_items

        platform_cookies = self.ig_cookies if platform == "instagram" else self.tt_cookies
        if platform_cookies and platform_cookies.exists():
            options["cookiefile"] = str(platform_cookies)
        elif platform_cookies:
            LOG.warning("Cookies file not found: %s", platform_cookies)

        if self.proxy:
            options["proxy"] = self.proxy

        if platform == "tiktok":
            target = self._impersonate_target()
            if target is not None:
                options["impersonate"] = target

        return options

    def _impersonate_target(self):
        if not self.impersonate:
            return None
        try:
            import curl_cffi  # noqa: F401
        except Exception:
            return None
        try:
            from yt_dlp.networking.impersonate import ImpersonateTarget

            target = ImpersonateTarget(client=self.impersonate)
            try:
                from yt_dlp.networking._curlcffi import CurlCFFIRequestHandler

                supported = CurlCFFIRequestHandler.supported_targets()
                if supported and not any(
                    (t.client or "").lower() == self.impersonate for t in supported
                ):
                    return None
            except Exception:
                pass
            return target
        except Exception:
            return None

    @staticmethod
    def _run_ytdlp(yt_dlp, options: dict, url: str):
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                return ydl.extract_info(url, download=True)
        except Exception as exc:
            # Purane yt-dlp ya missing curl_cffi par impersonation unavailable
            # ho sakta hai. Us case me bina impersonation ke ek retry.
            error_text = str(exc).lower()
            if "impersonate" in options and ("impersonate" in error_text or "curl_cffi" in error_text):
                retry_options = dict(options)
                retry_options.pop("impersonate", None)
                with yt_dlp.YoutubeDL(retry_options) as ydl:
                    return ydl.extract_info(url, download=True)
            raise

    def _maybe_cleanup(self) -> None:
        now = time.time()
        if now - self._last_cleanup < 3600:
            return
        self._last_cleanup = now
        try:
            for path in self.download_dir.iterdir():
                if not path.is_dir():
                    continue
                try:
                    if now - path.stat().st_mtime > 2 * 3600:
                        shutil.rmtree(path, ignore_errors=True)
                except OSError:
                    pass
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Small metadata helpers
# ---------------------------------------------------------------------------


def _dimension(obj, name: str) -> Optional[int]:
    try:
        dimensions = obj.dimensions
        if isinstance(dimensions, dict):
            value = dimensions.get(name)
            return int(value) if value else None
    except Exception:
        pass
    return None


def _info_exceeds_max(info, max_bytes: int) -> bool:
    """yt-dlp ne max-filesize ki wajah se download skip kiya ya nahi."""
    stack = [info]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        for key in ("filesize", "filesize_approx"):
            try:
                value = node.get(key)
                if value and int(value) > max_bytes:
                    return True
            except (TypeError, ValueError):
                pass
        entries = node.get("entries")
        if entries:
            stack.extend(entry for entry in entries if isinstance(entry, dict))
    return False


def _pick_metadata(info) -> dict:
    first = info if isinstance(info, dict) else {}
    entries = first.get("entries")
    if entries:
        for entry in entries:
            if isinstance(entry, dict):
                first = entry
                break

    def get(key):
        value = first.get(key)
        if value is None and isinstance(info, dict):
            value = info.get(key)
        return value

    title = str(get("title") or "").strip()
    caption = str(get("description") or title or "").strip()
    author = str(get("uploader") or get("channel") or "").strip()
    return {"title": title, "caption": caption, "author": author}


def _collect_media(workdir: Path, max_items: int) -> List[MediaFile]:
    files: List[MediaFile] = []
    try:
        paths = sorted(workdir.iterdir())
    except OSError:
        return files
    for path in paths:
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in MEDIA_EXTS:
            continue
        try:
            if path.stat().st_size <= 0:
                continue
        except OSError:
            continue
        kind = "video" if suffix in VIDEO_EXTS else "photo"
        files.append(MediaFile(path=path, kind=kind))
        if len(files) >= max_items:
            break
    return files


# ---------------------------------------------------------------------------
# CLI (bot VPS par test karne ke liye)
# ---------------------------------------------------------------------------


async def _cli() -> int:
    parser = argparse.ArgumentParser(description="Instagram/TikTok downloader test")
    parser.add_argument("url", help="Instagram ya TikTok URL")
    parser.add_argument("--keep", action="store_true", help="Keep downloaded files")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    downloader = SocialDownloader()
    print(f"Platform: {detect_platform(args.url)}")
    print(f"Max size: {downloader.max_size_mb:.0f} MB")
    print("Downloading...")
    try:
        result = await downloader.download(args.url)
    except DownloadError as exc:
        print(f"\nFAILED [{exc.code}]")
        print(exc.user_message)
        if exc.detail:
            print(f"Detail: {exc.detail}")
        return 1

    print(f"\nOK: {len(result.files)} file(s)")
    for media in result.files:
        try:
            size = media.path.stat().st_size / 1024 / 1024
        except OSError:
            size = 0
        print(f"  {media.kind:5} {media.path} ({size:.2f} MB)")
    print(f"Author: {result.author}")
    print(f"Caption: {result.caption[:200]}")
    print(f"Telegram caption: {result.make_caption()}")
    if not args.keep:
        result.cleanup()
        print("Temp files deleted (use --keep to keep them).")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_cli()))
