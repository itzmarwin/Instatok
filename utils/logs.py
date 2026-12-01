"""Logger-group messages for users and groups."""

from __future__ import annotations

import logging
from typing import Optional

from pyrogram import Client
from pyrogram.types import Chat, User

LOG = logging.getLogger(__name__)


def _display_name(user: Optional[User]) -> str:
    if user is None:
        return "Unknown"
    name = " ".join(part for part in (user.first_name, user.last_name) if part)
    return name or "Unknown"


def _username(user_or_chat) -> str:
    username = getattr(user_or_chat, "username", None)
    return f"@{username}" if username else "None"


def user_start_text(user: User, is_new: bool) -> str:
    return (
        "User started the bot\n\n"
        f"Name: {_display_name(user)}\n"
        f"ID: {user.id}\n"
        f"Username: {_username(user)}\n"
        f"New user: {'Yes' if is_new else 'No'}"
    )


def group_added_text(chat: Chat, added_by: Optional[User]) -> str:
    link = f"https://t.me/{chat.username}" if chat.username else "None"
    return (
        "Bot added to group\n\n"
        f"Title: {chat.title or 'Unknown'}\n"
        f"ID: {chat.id}\n"
        f"Username: {_username(chat)}\n"
        f"Link: {link}\n"
        f"Added by: {_display_name(added_by)} ({added_by.id if added_by else 'Unknown'})"
    )


def group_removed_text(chat: Chat, removed_by: Optional[User]) -> str:
    link = f"https://t.me/{chat.username}" if chat.username else "None"
    return (
        "Bot removed from group\n\n"
        f"Title: {chat.title or 'Unknown'}\n"
        f"ID: {chat.id}\n"
        f"Username: {_username(chat)}\n"
        f"Link: {link}\n"
        f"Removed by: {_display_name(removed_by)} ({removed_by.id if removed_by else 'Unknown'})"
    )


async def send_log(client: Client, logger_id: int, text: str) -> None:
    if not logger_id:
        return
    try:
        await client.send_message(
            logger_id,
            text,
            disable_web_page_preview=True,
        )
    except Exception:
        LOG.exception("Could not send logger message to %s", logger_id)
