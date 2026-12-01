import unittest
from pathlib import Path

from pyrogram.enums import ChatType

from config import Config
from plugins.broadcast import handle_broadcast
from plugins.group_events import handle_left_member, handle_new_members
from plugins.start import handle_start
from utils.messages import GROUP_START, PRIVATE_START


class FakeMe:
    id = 999
    username = "ActualBotUsername"


class FakeUser:
    def __init__(self, user_id, first_name="Test", last_name="", username=None):
        self.id = user_id
        self.first_name = first_name
        self.last_name = last_name
        self.username = username


class FakeChat:
    def __init__(self, chat_id, chat_type, title="Group", username=None):
        self.id = chat_id
        self.type = chat_type
        self.title = title
        self.username = username


class FakeStatus:
    def __init__(self):
        self.edits = []
        self.documents = []

    async def edit_text(self, text, **kwargs):
        self.edits.append(text)

    async def reply_document(self, document, caption=None, **kwargs):
        self.documents.append((document, caption))


class FakeMessage:
    def __init__(
        self,
        chat,
        user=None,
        text="",
        new_chat_members=None,
        left_chat_member=None,
        reply_to_message=None,
    ):
        self.chat = chat
        self.from_user = user
        self.text = text
        self.new_chat_members = new_chat_members
        self.left_chat_member = left_chat_member
        self.reply_to_message = reply_to_message
        self.replies = []

    async def reply_text(self, text, **kwargs):
        status = FakeStatus()
        self.replies.append((text, kwargs, status))
        return status


class FakeClient:
    def __init__(self):
        self.me = FakeMe()
        self.logs = []

    async def get_me(self):
        return self.me

    async def send_message(self, chat_id, text, **kwargs):
        self.logs.append((chat_id, text))


class FakeDB:
    def __init__(self):
        self.users = set()
        self.chats = set()

    async def add_user(self, user_id, first_name=None, username=None):
        if user_id in self.users:
            return False
        self.users.add(user_id)
        return True

    async def add_chat(self, chat_id, title=None, username=None):
        if chat_id in self.chats:
            return False
        self.chats.add(chat_id)
        return True

    async def remove_chat(self, chat_id):
        if chat_id in self.chats:
            self.chats.remove(chat_id)
            return True
        return False

    async def get_users(self):
        return sorted(self.users)

    async def get_chats(self):
        return sorted(self.chats)


def make_config():
    return Config(
        api_id=1,
        api_hash="hash",
        bot_token="token",
        mongo_url="mongodb://localhost",
        mongo_db="test",
        owner_id=5,
        logger_id=-100777,
        support_chat="https://t.me/Support",
        support_channel="https://t.me/Updates",
        workdir=Path("/tmp"),
        session_name="test",
    )


class StartHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_start_message_and_new_user_log(self):
        client = FakeClient()
        db = FakeDB()
        config = make_config()
        user = FakeUser(100, "Alice", username="alice")
        message = FakeMessage(
            FakeChat(100, ChatType.PRIVATE),
            user=user,
        )

        await handle_start(client, message, db, config)

        self.assertEqual(message.replies[0][0], PRIVATE_START)
        self.assertEqual(db.users, {100})
        self.assertEqual(client.logs[0][0], config.logger_id)
        self.assertIn("User started the bot", client.logs[0][1])
        self.assertIn("New user: Yes", client.logs[0][1])

        await handle_start(client, message, db, config)
        self.assertIn("New user: No", client.logs[-1][1])
        self.assertEqual(len(client.logs), 2)

    async def test_group_start_message_and_group_log(self):
        client = FakeClient()
        db = FakeDB()
        config = make_config()
        message = FakeMessage(
            FakeChat(-1001, ChatType.GROUP, title="Test Group"),
            user=FakeUser(5, "Owner"),
        )

        await handle_start(client, message, db, config)

        self.assertEqual(message.replies[0][0], GROUP_START)
        self.assertEqual(db.chats, {-1001})
        self.assertIn("Bot added to group", client.logs[0][1])

        await handle_start(client, message, db, config)
        self.assertEqual(len(client.logs), 1)


class GroupEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_added_to_group(self):
        client = FakeClient()
        db = FakeDB()
        config = make_config()
        message = FakeMessage(
            FakeChat(-1002, ChatType.SUPERGROUP, title="New Group", username="newgroup"),
            user=FakeUser(5, "Owner"),
            new_chat_members=[FakeUser(999, "Bot")],
        )

        await handle_new_members(client, message, db, config)

        self.assertEqual(message.replies[0][0], GROUP_START)
        self.assertEqual(db.chats, {-1002})
        self.assertIn("Bot added to group", client.logs[0][1])
        self.assertIn("newgroup", client.logs[0][1])

    async def test_bot_removed_from_group(self):
        client = FakeClient()
        db = FakeDB()
        await db.add_chat(-1003)
        config = make_config()
        message = FakeMessage(
            FakeChat(-1003, ChatType.SUPERGROUP, title="Old Group"),
            user=FakeUser(5, "Owner"),
            left_chat_member=FakeUser(999, "Bot"),
        )

        await handle_left_member(client, message, db, config)

        self.assertEqual(db.chats, set())
        self.assertIn("Bot removed from group", client.logs[0][1])


class FakeBroadcastPayload:
    def __init__(self):
        self.targets = []

    async def copy(self, target):
        self.targets.append(target)


class BroadcastTests(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_copies_to_users_and_groups(self):
        client = FakeClient()
        db = FakeDB()
        db.users = {1, 2}
        db.chats = {-1001}
        config = make_config()
        payload = FakeBroadcastPayload()
        message = FakeMessage(
            FakeChat(5, ChatType.PRIVATE),
            user=FakeUser(5, "Owner"),
            text="/broadcast",
            reply_to_message=payload,
        )

        await handle_broadcast(client, message, db, config)

        self.assertEqual(sorted(payload.targets), [-1001, 1, 2])
        summary = message.replies[0][2].edits[-1]
        self.assertIn("Broadcast finished.", summary)
        self.assertIn("Users: 2/2", summary)
        self.assertIn("Groups: 1/1", summary)


if __name__ == "__main__":
    unittest.main()
