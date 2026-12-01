import unittest

from mongomock_motor import AsyncMongoMockClient

from database import Database


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncMongoMockClient()
        self.db = Database(
            "mongodb://localhost:27017",
            "test_db",
            client=self.client,
        )
        await self.db.load_cache()

    async def test_users_are_added_once(self):
        self.assertTrue(await self.db.add_user(100, "Test", "tester"))
        self.assertFalse(await self.db.add_user(100, "Test", "tester"))
        self.assertTrue(await self.db.is_user(100))
        self.assertEqual(await self.db.get_users(), [100])

    async def test_chats_are_added_and_removed(self):
        self.assertTrue(await self.db.add_chat(-1001, "Group", "group"))
        self.assertFalse(await self.db.add_chat(-1001, "Group", "group"))
        self.assertTrue(await self.db.is_chat(-1001))
        self.assertEqual(await self.db.get_chats(), [-1001])

        self.assertTrue(await self.db.remove_chat(-1001))
        self.assertFalse(await self.db.is_chat(-1001))
        self.assertEqual(await self.db.get_chats(), [])

    async def test_stats(self):
        await self.db.add_user(1)
        await self.db.add_user(2)
        await self.db.add_chat(-1001)
        self.assertEqual(await self.db.stats(), {"users": 2, "chats": 1})


if __name__ == "__main__":
    unittest.main()
