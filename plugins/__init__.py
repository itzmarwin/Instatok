"""Handler registration for the standalone bot."""

from __future__ import annotations

from pyrogram import Client

from config import Config
from database import Database


def register_all(app: Client, db: Database, config: Config) -> None:
    from plugins import broadcast, group_events, social, start

    start.register(app, db, config)
    group_events.register(app, db, config)
    social.register(app, db, config)
    broadcast.register(app, db, config)
