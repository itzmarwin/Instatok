"""Owner-only /broadcast command."""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from typing import Optional, Tuple

from pyrogram import Client, filters
from pyrogram.errors import FloodWait
from pyrogram.handlers import MessageHandler
from pyrogram.types import Message

from config import Config
from database import Database
from utils.messages import BROADCAST_USAGE

LOG = logging.getLogger(__name__)
_broadcast_lock = asyncio.Lock()


async def _copy_or_send(
    client: Client,
    reply: Optional[Message],
    text: Optional[str],
    target: int,
) -> None:
    if reply is not None:
        await reply.copy(target)
    else:
        await client.send_message(
            target,
            text or "",
            disable_web_page_preview=True,
        )


async def _send_with_retry(
    client: Client,
    reply: Optional[Message],
    text: Optional[str],
    target: int,
) -> Tuple[bool, Optional[str]]:
    for attempt in range(2):
        try:
            await _copy_or_send(client, reply, text, target)
            return True, None
        except FloodWait as exc:
            if attempt == 0:
                await asyncio.sleep(exc.value + 2)
                continue
            return False, f"FloodWait {exc.value}s"
        except Exception as exc:
            return False, f"{type(exc).__name__}: {str(exc)[:180]}"
    return False, "Unknown error"


async def _edit_status(status: Message, text: str) -> None:
    try:
        await status.edit_text(text)
    except Exception:
        LOG.debug("Could not edit broadcast status", exc_info=True)


async def handle_broadcast(
    client: Client,
    message: Message,
    db: Database,
    config: Config,
) -> None:
    if message.from_user is None or message.from_user.id != config.owner_id:
        return

    reply = message.reply_to_message
    text: Optional[str] = None
    if reply is None:
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await message.reply_text(BROADCAST_USAGE)
            return
        text = parts[1].strip()

    if _broadcast_lock.locked():
        await message.reply_text("A broadcast is already running.")
        return

    status = await message.reply_text("Broadcast started...")
    users = await db.get_users()
    chats = await db.get_chats()
    user_total = len(users)
    chat_total = len(chats)

    sent_users = 0
    sent_chats = 0
    failed = 0
    processed = 0
    failures: list[str] = []

    async with _broadcast_lock:
        for user_id in users:
            ok, error = await _send_with_retry(client, reply, text, user_id)
            if ok:
                sent_users += 1
            else:
                failed += 1
                failures.append(f"user {user_id}: {error}")
            processed += 1
            if processed % 25 == 0:
                await _edit_status(
                    status,
                    f"Broadcast in progress...\n\n"
                    f"Users: {sent_users}/{user_total}\n"
                    f"Groups: {sent_chats}/{chat_total}\n"
                    f"Failed: {failed}",
                )
            await asyncio.sleep(0.1)

        for chat_id in chats:
            ok, error = await _send_with_retry(client, reply, text, chat_id)
            if ok:
                sent_chats += 1
            else:
                failed += 1
                failures.append(f"chat {chat_id}: {error}")
            processed += 1
            if processed % 25 == 0:
                await _edit_status(
                    status,
                    f"Broadcast in progress...\n\n"
                    f"Users: {sent_users}/{user_total}\n"
                    f"Groups: {sent_chats}/{chat_total}\n"
                    f"Failed: {failed}",
                )
            await asyncio.sleep(0.1)

    summary = (
        "Broadcast finished.\n\n"
        f"Users: {sent_users}/{user_total}\n"
        f"Groups: {sent_chats}/{chat_total}\n"
        f"Failed: {failed}"
    )

    if failures:
        error_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                delete=False,
                suffix=".txt",
                encoding="utf-8",
            ) as handle:
                handle.write("\n".join(failures))
                error_path = handle.name
            await status.reply_document(
                document=error_path,
                caption=summary,
            )
        except Exception:
            LOG.exception("Could not send broadcast failure report")
            await _edit_status(status, summary)
        finally:
            if error_path:
                try:
                    os.remove(error_path)
                except OSError:
                    pass
    else:
        await _edit_status(status, summary)


def register(app: Client, db: Database, config: Config) -> None:
    async def _handler(client: Client, message: Message) -> None:
        await handle_broadcast(client, message, db, config)

    app.add_handler(
        MessageHandler(
            _handler,
            filters.command("broadcast") & filters.user(config.owner_id),
        ),
        group=1,
    )
