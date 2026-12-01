"""Group add/remove events and logger notifications."""

from __future__ import annotations

from pyrogram import Client, filters
from pyrogram.handlers import MessageHandler
from pyrogram.types import Message

from config import Config
from database import Database
from utils.logs import group_added_text, group_removed_text, send_log
from utils.messages import GROUP_START, start_keyboard


async def handle_new_members(
    client: Client,
    message: Message,
    db: Database,
    config: Config,
) -> None:
    members = message.new_chat_members or []
    me = client.me or await client.get_me()
    if not any(member.id == me.id for member in members):
        return

    is_new = await db.add_chat(
        message.chat.id,
        message.chat.title,
        message.chat.username,
    )
    await message.reply_text(
        GROUP_START,
        reply_markup=start_keyboard(config.support_chat, config.support_channel),
        parse_mode=None,
        quote=True,
        disable_web_page_preview=True,
    )
    if is_new:
        await send_log(
            client,
            config.logger_id,
            group_added_text(message.chat, message.from_user),
        )


async def handle_left_member(
    client: Client,
    message: Message,
    db: Database,
    config: Config,
) -> None:
    member = message.left_chat_member
    if member is None:
        return

    me = client.me or await client.get_me()
    if member.id != me.id:
        return

    await db.remove_chat(message.chat.id)
    await send_log(
        client,
        config.logger_id,
        group_removed_text(message.chat, message.from_user),
    )


def register(app: Client, db: Database, config: Config) -> None:
    async def _new_members(client: Client, message: Message) -> None:
        await handle_new_members(client, message, db, config)

    async def _left_member(client: Client, message: Message) -> None:
        await handle_left_member(client, message, db, config)

    app.add_handler(
        MessageHandler(_new_members, filters.new_chat_members),
        group=7,
    )
    app.add_handler(
        MessageHandler(_left_member, filters.left_chat_member),
        group=8,
    )
