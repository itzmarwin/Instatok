"""Bot-facing text and keyboards."""

from __future__ import annotations

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

PRIVATE_START = (
    "Hey, welcome!\n\n"
    "You can send me any Instagram or TikTok link and I'll get the media for you. "
    "Reels, posts, photos or videos just share the link and I'll send it right here.\n\n"
    "You don't need to do anything else. Just send a link to get started."
)

GROUP_START = (
    "Hey everyone!\n\n"
    "I'm here to download Instagram and TikTok media. Whenever someone shares a link, "
    "I'll try to fetch the video or photo and send it here.\n\n"
    "No need to tag or mention me. Just share the link and I'll take care of the rest."
)

BROADCAST_USAGE = (
    "Reply to a message with /broadcast to send it to all users and groups, "
    "or use /broadcast <text>."
)


def start_keyboard(support_chat: str, support_channel: str) -> InlineKeyboardMarkup:
    """Support and updates buttons used in both private and group starts."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Support", url=support_chat),
                InlineKeyboardButton("Updates", url=support_channel),
            ]
        ]
    )
