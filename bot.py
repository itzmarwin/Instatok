#!/usr/bin/env python3
"""Standalone Pyrogram bot: Instagram/TikTok downloader + owner tools."""

from __future__ import annotations

import asyncio
import logging

from pyrogram import Client, idle
from pyrogram.enums import ParseMode

from config import load_config
from database import Database
from plugins import register_all

LOG = logging.getLogger("insta_tiktok_bot")


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    logging.getLogger("pyrogram").setLevel(logging.INFO)


async def main() -> None:
    setup_logging()
    config = load_config()

    db = Database(config.mongo_url, config.mongo_db)
    try:
        await db.connect()
    except Exception as exc:
        raise SystemExit(f"Database connection failed: {exc}") from exc
    LOG.info("Connected to MongoDB database %s", config.mongo_db)

    app = Client(
        config.session_name,
        api_id=config.api_id,
        api_hash=config.api_hash,
        bot_token=config.bot_token,
        workdir=str(config.workdir),
        parse_mode=ParseMode.DISABLED,
    )
    register_all(app, db, config)

    await app.start()
    try:
        me = await app.get_me()
        username = me.username or ""
        LOG.info("Bot started as @%s (%s)", username, me.id)
        try:
            await app.send_message(
                config.logger_id,
                f"Bot started.\n\nUsername: @{username}\nID: {me.id}",
                disable_web_page_preview=True,
            )
        except Exception:
            LOG.exception("Could not send startup message to logger group %s", config.logger_id)

        await idle()
    finally:
        await app.stop()
        await db.close()
        LOG.info("Bot stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
