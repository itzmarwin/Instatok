import unittest
from pathlib import Path
from unittest.mock import patch

from pyrogram.enums import ChatType

import plugins.social as social_plugin
from plugins.social import handle_social


class FakeMe:
    username = "ActualBot"


class FakeUser:
    id = 7


class FakeChat:
    id = -10055
    type = ChatType.GROUP
    title = "Group"
    username = None


class FakeClient:
    me = FakeMe()

    async def get_me(self):
        return self.me


class FakeStatus:
    def __init__(self):
        self.deleted = False

    async def delete(self):
        self.deleted = True

    async def edit_text(self, text):
        pass


class FakeMedia:
    kind = "photo"
    path = Path("/tmp/test.jpg")
    duration = 0
    width = 0
    height = 0


class FakeResult:
    def __init__(self, url):
        self.source_url = url
        self.caption = "No mention needed"
        self.title = ""
        self.files = [FakeMedia()]
        self.music = None

    def cleanup(self):
        pass


class FakeDownloader:
    def __init__(self):
        self.urls = []

    async def download(self, url):
        self.urls.append(url)
        return FakeResult(url)


class FakeMessage:
    def __init__(self, text):
        self.chat = FakeChat()
        self.from_user = FakeUser()
        self.text = text
        self.caption = None
        self.captions = []
        self.status = None

    async def reply_text(self, text, **kwargs):
        self.status = FakeStatus()
        return self.status

    async def reply_photo(self, photo, caption, **kwargs):
        self.captions.append(caption)


class FakeDB:
    def __init__(self):
        self.chats = set()

    async def add_chat(self, chat_id, title=None, username=None):
        self.chats.add(chat_id)
        return True


class SocialDetectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original = social_plugin.downloader
        self.downloader = FakeDownloader()
        social_plugin.downloader = self.downloader
        social_plugin._last_used.clear()

    async def asyncTearDown(self):
        social_plugin.downloader = self.original

    async def test_group_link_without_mention_is_processed(self):
        url = "https://www.instagram.com/reel/DgZOQkFAAgC/"
        message = FakeMessage(url)
        db = FakeDB()

        await handle_social(FakeClient(), message, db)

        self.assertEqual(self.downloader.urls, [url])
        self.assertEqual(db.chats, {-10055})
        self.assertEqual(
            message.captions,
            ["No mention needed\n\nvia @ActualBot"],
        )
        self.assertTrue(message.status.deleted)

    async def test_commands_are_ignored(self):
        message = FakeMessage("/broadcast https://www.instagram.com/reel/DgZOQkFAAgC/")
        await handle_social(FakeClient(), message, FakeDB())
        self.assertEqual(self.downloader.urls, [])

    async def test_instagram_share_link_is_resolved(self):
        share_url = "https://www.instagram.com/share/BAYYDWrFL6"
        post_url = "https://www.instagram.com/p/DgPdWWWTuVu/"
        message = FakeMessage(share_url)

        with patch.object(social_plugin, "_resolve_share_sync", return_value=post_url):
            await handle_social(FakeClient(), message, FakeDB())

        self.assertEqual(self.downloader.urls, [post_url])
        self.assertEqual(message.captions, ["No mention needed\n\nvia @ActualBot"])


if __name__ == "__main__":
    unittest.main()
