"""Configuration loader for the standalone Instagram/TikTok bot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # dotenv is listed in requirements.txt
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent


def _load_env() -> None:
    if load_dotenv is not None:
        load_dotenv(BASE_DIR / ".env")


# Load early so SOCIAL_DL_* settings are available while plugins import.
_load_env()


def _env_int(name: str, default: int = 0) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"{name} must be a number.") from exc


def _env_text(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _normalize_tg_url(value: str) -> str:
    """Accept @name, t.me/name or a full URL and return a t.me URL."""
    value = (value or "").strip()
    if not value:
        return ""
    if value.startswith("@"):
        return f"https://t.me/{value[1:]}"
    if value.startswith("t.me/"):
        return f"https://{value}"
    if value.startswith(("https://", "http://")):
        return value
    return f"https://t.me/{value}"


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    mongo_url: str
    mongo_db: str
    owner_id: int
    logger_id: int
    support_chat: str
    support_channel: str
    workdir: Path
    session_name: str


def load_config() -> Config:
    _load_env()

    api_id = _env_int("API_ID")
    api_hash = _env_text("API_HASH")
    bot_token = _env_text("BOT_TOKEN")
    mongo_url = _env_text("MONGO_URL")
    mongo_db = _env_text("MONGO_DB", "insta_tiktok_bot")
    owner_id = _env_int("OWNER_ID")
    logger_id = _env_int("LOGGER_ID")
    support_chat = _normalize_tg_url(_env_text("SUPPORT_CHAT"))
    support_channel = _normalize_tg_url(_env_text("SUPPORT_CHANNEL"))
    workdir = Path(_env_text("WORKDIR", str(BASE_DIR))).expanduser()
    session_name = _env_text("SESSION_NAME", "insta_tiktok_bot")

    required = {
        "API_ID": api_id,
        "API_HASH": api_hash,
        "BOT_TOKEN": bot_token,
        "MONGO_URL": mongo_url,
        "OWNER_ID": owner_id,
        "LOGGER_ID": logger_id,
        "SUPPORT_CHAT": support_chat,
        "SUPPORT_CHANNEL": support_channel,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise SystemExit(
            "Missing required environment variables: " + ", ".join(missing)
        )

    workdir.mkdir(parents=True, exist_ok=True)

    return Config(
        api_id=api_id,
        api_hash=api_hash,
        bot_token=bot_token,
        mongo_url=mongo_url,
        mongo_db=mongo_db or "insta_tiktok_bot",
        owner_id=owner_id,
        logger_id=logger_id,
        support_chat=support_chat,
        support_channel=support_channel,
        workdir=workdir,
        session_name=session_name or "insta_tiktok_bot",
    )
