"""MongoDB storage for users and groups.

The layout mirrors the simple AnonXMusic-style collections:

    users: {_id: user_id, joined_at: datetime, first_name: str, username: str}
    chats: {_id: chat_id, added_at: datetime, title: str, username: str}

Only the integer ``_id`` is required for broadcasts. The extra fields are
useful for the logger group and for debugging.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional, Set

from motor.motor_asyncio import AsyncIOMotorClient

LOG = logging.getLogger(__name__)


class Database:
    def __init__(
        self,
        mongo_url: str,
        db_name: str = "insta_tiktok_bot",
        client: Optional[AsyncIOMotorClient] = None,
    ) -> None:
        self.client = client or AsyncIOMotorClient(
            mongo_url,
            serverSelectionTimeoutMS=12500,
            tz_aware=True,
        )
        self.db = self.client[db_name]
        self.users = self.db.users
        self.chats = self.db.chats
        self.cache = self.db.cache

        self._users: Set[int] = set()
        self._chats: Set[int] = set()

    async def connect(self) -> None:
        await self.client.admin.command("ping")
        await self.load_cache()

    async def close(self) -> None:
        self.client.close()

    async def load_cache(self) -> None:
        self._users = {doc["_id"] async for doc in self.users.find({}, {"_id": 1})}
        self._chats = {doc["_id"] async for doc in self.chats.find({}, {"_id": 1})}
        LOG.info("Database loaded: %s users, %s groups", len(self._users), len(self._chats))

    async def add_user(
        self,
        user_id: int,
        first_name: Optional[str] = None,
        username: Optional[str] = None,
    ) -> bool:
        """Add a user and return True only when it was not already stored."""
        if user_id in self._users:
            return False

        now = datetime.now(timezone.utc)
        result = await self.users.update_one(
            {"_id": user_id},
            {
                "$setOnInsert": {
                    "joined_at": now,
                    "first_name": first_name or "",
                    "username": username or "",
                }
            },
            upsert=True,
        )
        self._users.add(user_id)
        return result.upserted_id is not None

    async def add_chat(
        self,
        chat_id: int,
        title: Optional[str] = None,
        username: Optional[str] = None,
    ) -> bool:
        """Add a group and return True only when it was not already stored."""
        if chat_id in self._chats:
            return False

        now = datetime.now(timezone.utc)
        result = await self.chats.update_one(
            {"_id": chat_id},
            {
                "$setOnInsert": {
                    "added_at": now,
                    "title": title or "",
                    "username": username or "",
                }
            },
            upsert=True,
        )
        self._chats.add(chat_id)
        return result.upserted_id is not None

    async def remove_chat(self, chat_id: int) -> bool:
        result = await self.chats.delete_one({"_id": chat_id})
        self._chats.discard(chat_id)
        return result.deleted_count > 0

    async def is_user(self, user_id: int) -> bool:
        if user_id in self._users:
            return True
        doc = await self.users.find_one({"_id": user_id}, {"_id": 1})
        if doc:
            self._users.add(user_id)
            return True
        return False

    async def is_chat(self, chat_id: int) -> bool:
        if chat_id in self._chats:
            return True
        doc = await self.chats.find_one({"_id": chat_id}, {"_id": 1})
        if doc:
            self._chats.add(chat_id)
            return True
        return False

    async def get_users(self) -> list[int]:
        if not self._users:
            await self.load_cache()
        return list(self._users)

    async def get_chats(self) -> list[int]:
        if not self._chats:
            await self.load_cache()
        return list(self._chats)

    async def stats(self) -> dict[str, int]:
        return {
            "users": len(self._users),
            "chats": len(self._chats),
        }
