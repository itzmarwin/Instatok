"""Instagram/TikTok link detection and media delivery.

The download engine is the existing ``social_dl.py``. This module only keeps
the Pyrogram delivery behaviour (albums, video/photo fallback, music) and adds
the shared 500-character caption formatter.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Optional
from urllib.parse import urlparse

import requests
from pyrogram import Client, filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.handlers import MessageHandler
from pyrogram.types import InputMediaPhoto, InputMediaVideo, Message

from social_dl import SocialDownloader, extract_social_links, format_error
from utils.captions import format_caption

LOG = logging.getLogger(__name__)

COOLDOWN_SECONDS = float(os.getenv("SOCIAL_DL_COOLDOWN", "15"))
MAX_LINKS_PER_MESSAGE = max(1, int(os.getenv("SOCIAL_DL_MAX_LINKS", "2")))
MAX_ALBUM_ITEMS = 10

_allowed_raw = os.getenv("SOCIAL_DL_ALLOWED_CHATS", "").strip()
ALLOWED_CHATS = {
    int(value)
    for value in _allowed_raw.replace(",", " ").split()
    if value.lstrip("-").isdigit()
}

_last_used: dict[tuple[int, int], float] = {}
downloader: Optional[SocialDownloader] = None

_IG_SHARE_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/share/[A-Za-z0-9_-]+/?(?:\?[^\s<]*)?",
    re.IGNORECASE,
)
_SHARE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept-Language": "en-US,en;q=0.9",
}
_IG_POST_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+",
    re.IGNORECASE,
)


def _allowed(chat_id: int) -> bool:
    return not ALLOWED_CHATS or chat_id in ALLOWED_CHATS


def _cooldown_ok(chat_id: int, user_id: int) -> bool:
    now = time.monotonic()
    key = (chat_id, user_id)
    if now - _last_used.get(key, 0.0) < COOLDOWN_SECONDS:
        return False
    _last_used[key] = now
    if len(_last_used) > 5000:
        cutoff = now - 3600
        for old_key, used_at in list(_last_used.items()):
            if used_at < cutoff:
                _last_used.pop(old_key, None)
    return True


def _canonical_post_url(html: str) -> str:
    for tag in re.findall(r"<link\b[^>]*>", html, re.IGNORECASE):
        if not re.search(r"""rel\s*=\s*["']canonical["']""", tag, re.IGNORECASE):
            continue
        href = re.search(r"""href\s*=\s*["']([^"']+)["']""", tag, re.IGNORECASE)
        if href:
            match = _IG_POST_RE.search(href.group(1))
            if match:
                return match.group(0)
    match = _IG_POST_RE.search(html)
    return match.group(0) if match else ""


def _resolve_share_sync(url: str) -> str:
    """Follow an instagram.com/share/... redirect to its canonical post URL."""
    try:
        with requests.get(
            url,
            headers=_SHARE_HEADERS,
            allow_redirects=True,
            timeout=20,
            stream=True,
        ) as response:
            final_url = response.url
            if "/share/" in urlparse(final_url).path:
                final_url = _canonical_post_url(response.text) or final_url
        host = urlparse(final_url).netloc.lower()
        if host == "instagr.am" or host == "instagram.com" or host.endswith(
            (".instagram.com", ".instagr.am")
        ):
            return final_url
    except Exception:
        LOG.warning("Could not resolve Instagram share link: %s", url, exc_info=True)
    return url


async def _resolve_share_links(text: str) -> str:
    if not text or "instagram.com/share/" not in text.lower():
        return text

    share_urls = list(dict.fromkeys(_IG_SHARE_RE.findall(text)))
    if not share_urls:
        return text

    resolved_urls = await asyncio.gather(
        *(asyncio.to_thread(_resolve_share_sync, url) for url in share_urls)
    )
    for original, resolved in zip(share_urls, resolved_urls):
        if resolved != original:
            LOG.info("Resolved Instagram share link: %s -> %s", original, resolved)
            text = text.replace(original, resolved)
    return text


async def _safe_delete(message: Optional[Message]) -> None:
    if message is None:
        return
    try:
        await message.delete()
    except Exception:
        try:
            await message.edit_text("Sent")
        except Exception:
            pass


async def _send_one(message: Message, media, caption: str) -> None:
    if media.kind == "video":
        try:
            await message.reply_video(
                video=str(media.path),
                caption=caption,
                parse_mode=ParseMode.DISABLED,
                supports_streaming=True,
                duration=int(media.duration or 0),
                width=media.width or 0,
                height=media.height or 0,
            )
            return
        except Exception:
            LOG.exception("Video send failed, document fallback: %s", media.path)
    else:
        try:
            await message.reply_photo(
                photo=str(media.path),
                caption=caption,
                parse_mode=ParseMode.DISABLED,
            )
            return
        except Exception:
            LOG.exception("Photo send failed, document fallback: %s", media.path)

    await message.reply_document(
        document=str(media.path),
        caption=caption,
        parse_mode=ParseMode.DISABLED,
    )


async def _send_music(message: Message, music) -> None:
    if music is None:
        return
    try:
        await message.reply_audio(
            audio=str(music.path),
            caption="Music",
            parse_mode=ParseMode.DISABLED,
            duration=int(music.duration or 0),
            performer=music.artist or None,
            title=music.title or None,
        )
        return
    except Exception:
        LOG.exception("Audio send failed, document fallback: %s", music.path)

    try:
        await message.reply_document(
            document=str(music.path),
            caption="Music",
            parse_mode=ParseMode.DISABLED,
        )
    except Exception:
        LOG.exception("Music document send failed: %s", music.path)


async def _send_result(message: Message, result, bot_username: str) -> None:
    caption = format_caption(
        result.caption,
        bot_username,
        fallback=result.title,
    )
    files = result.files[:MAX_ALBUM_ITEMS]
    if not files:
        return

    if len(files) == 1:
        await _send_one(message, files[0], caption)
        await _send_music(message, result.music)
        return

    album = []
    for index, media in enumerate(files):
        item_caption = caption if index == 0 else ""
        if media.kind == "video":
            album.append(
                InputMediaVideo(
                    media=str(media.path),
                    caption=item_caption,
                    parse_mode=ParseMode.DISABLED,
                    supports_streaming=True,
                    duration=int(media.duration or 0),
                    width=media.width or 0,
                    height=media.height or 0,
                )
            )
        else:
            album.append(
                InputMediaPhoto(
                    media=str(media.path),
                    caption=item_caption,
                    parse_mode=ParseMode.DISABLED,
                )
            )

    try:
        await message.reply_media_group(media=album, quote=True)
    except Exception:
        LOG.exception("Media group send failed, sending files one by one")
        for index, media in enumerate(files):
            item_caption = caption if index == 0 else ""
            try:
                await _send_one(message, media, item_caption)
            except Exception:
                LOG.exception("Individual send failed: %s", media.path)

    await _send_music(message, result.music)


async def _bot_username(client: Client) -> str:
    if client.me and client.me.username:
        return client.me.username
    me = await client.get_me()
    return me.username or ""


async def handle_social(
    client: Client,
    message: Message,
    db,
) -> None:
    if downloader is None:
        LOG.error("Social downloader is not registered")
        return

    text = message.text or message.caption or ""
    if message.text and message.text.startswith("/"):
        return
    text = await _resolve_share_links(text)
    links = extract_social_links(text)
    if not links or not _allowed(message.chat.id):
        return

    if message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        await db.add_chat(
            message.chat.id,
            message.chat.title,
            message.chat.username,
        )

    user_id = message.from_user.id if message.from_user else 0
    if not _cooldown_ok(message.chat.id, user_id):
        return

    bot_username = await _bot_username(client)

    for url in links[:MAX_LINKS_PER_MESSAGE]:
        status: Optional[Message] = None
        result = None
        try:
            LOG.info("Social link detected in %s: %s", message.chat.id, url)
            status = await message.reply_text("Downloading...", quote=True)
            result = await downloader.download(url)
            LOG.info("Downloaded %s file(s) from %s", len(result.files), url)
            await _send_result(message, result, bot_username)
            LOG.info("Sent media to chat %s", message.chat.id)
            await _safe_delete(status)
        except Exception as exc:
            LOG.exception("Social download failed for %s", url)
            if status is not None:
                try:
                    await status.edit_text(format_error(exc))
                except Exception:
                    pass
        finally:
            if result is not None:
                result.cleanup()


def register(app: Client, db, config) -> None:
    global downloader
    if downloader is None:
        download_dir = os.getenv("SOCIAL_DL_DIR") or str(
            config.workdir / "downloads" / "social"
        )
        downloader = SocialDownloader(download_dir=download_dir)

    async def _handler(client: Client, message: Message) -> None:
        await handle_social(client, message, db)

    app.add_handler(
        MessageHandler(
            _handler,
            filters.text | filters.caption,
        ),
        group=2,
    )
