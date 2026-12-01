"""Private and group /start-/help handlers."""

from __future__ import annotations

from pyrogram import Client, filters
from pyrogram.enums import ChatType
from pyrogram.handlers import MessageHandler
from pyrogram.types import Message

from config import Config
from database import Database
from utils.logs import group_added_text, send_log, user_start_text
from utils.messages import GROUP_START, PRIVATE_START, start_keyboard


async def handle_start(
    client: Client,
    message: Message,
    db: Database,
    config: Config,
) -> None:
    if message.chat.type == ChatType.PRIVATE and message.from_user is None:
        return

    keyboard = start_keyboard(config.support_chat, config.support_channel)

    if message.chat.type == ChatType.PRIVATE:
        is_new = await db.add_user(
            message.from_user.id,
            message.from_user.first_name,
            message.from_user.username,
        )
        await message.reply_text(
            PRIVATE_START,
            reply_markup=keyboard,
            parse_mode=None,
            disable_web_page_preview=True,
        )
        await send_log(
            client,
            config.logger_id,
            user_start_text(message.from_user, is_new),
        )
        return

    is_new = await db.add_chat(
        message.chat.id,
        message.chat.title,
        message.chat.username,
    )
    await message.reply_text(
        GROUP_START,
        reply_markup=keyboard,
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


def register(app: Client, db: Database, config: Config) -> None:
    async def _handler(client: Client, message: Message) -> None:
        await handle_start(client, message, db, config)

    app.add_handler(
        MessageHandler(_handler, filters.command(["start", "help"])),
        group=0,
    )
