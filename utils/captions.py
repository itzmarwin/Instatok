"""Shared caption formatting for Instagram and TikTok media."""

from __future__ import annotations

import re
from typing import Optional

CAPTION_LIMIT = 500
ELLIPSIS = "..."


def format_caption(
    caption: Optional[str],
    bot_username: str,
    fallback: Optional[str] = None,
) -> str:
    """Return ``caption`` capped at 500 characters plus ``via @username``.

    The username is deliberately outside the 500-character limit. A trailing
    branding line already present in the source caption is replaced instead of
    being duplicated.
    """
    text = (caption or fallback or "").strip()
    username = (bot_username or "").strip().lstrip("@")
    branding = f"via @{username}" if username else ""

    if branding:
        trailing_branding = re.compile(
            rf"(?:[ \t]*\n+)*{re.escape(branding)}[ \t]*$",
            re.IGNORECASE,
        )
        while True:
            cleaned = trailing_branding.sub("", text).rstrip()
            if cleaned == text:
                break
            text = cleaned

    if len(text) > CAPTION_LIMIT:
        # Keep the complete result at or below CAPTION_LIMIT, including "..."
        text = text[: CAPTION_LIMIT - len(ELLIPSIS)].rstrip() + ELLIPSIS

    if not text:
        return branding
    if not branding:
        return text
    return f"{text}\n\n{branding}"
