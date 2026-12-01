import unittest
from pathlib import Path

from plugins.social import _send_result


class FakeMedia:
    def __init__(self, kind="photo", name="file.jpg"):
        self.kind = kind
        self.path = Path("/tmp") / name
        self.duration = 0
        self.width = 0
        self.height = 0


class FakeResult:
    def __init__(self, caption="", title="", files=None):
        self.caption = caption
        self.title = title
        self.files = files or []
        self.music = None


class FakeMessage:
    def __init__(self):
        self.captions = []
        self.albums = []

    async def reply_photo(self, photo, caption, **kwargs):
        self.captions.append(caption)

    async def reply_video(self, video, caption, **kwargs):
        self.captions.append(caption)

    async def reply_media_group(self, media, **kwargs):
        self.albums.append(media)


class SocialDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_photo_short_caption(self):
        message = FakeMessage()
        result = FakeResult(caption="Short caption", files=[FakeMedia()])
        await _send_result(message, result, "ActualBot")
        self.assertEqual(message.captions, ["Short caption\n\nvia @ActualBot"])

    async def test_empty_caption_still_has_branding(self):
        message = FakeMessage()
        result = FakeResult(caption="", title="", files=[FakeMedia()])
        await _send_result(message, result, "ActualBot")
        self.assertEqual(message.captions, ["via @ActualBot"])

    async def test_long_caption_is_truncated_before_branding(self):
        message = FakeMessage()
        result = FakeResult(caption="x" * 700, files=[FakeMedia()])
        await _send_result(message, result, "ActualBot")
        caption = message.captions[0]
        body, branding = caption.split("\n\n")
        self.assertEqual(len(body), 500)
        self.assertTrue(body.endswith("..."))
        self.assertEqual(branding, "via @ActualBot")

    async def test_album_caption_appears_once(self):
        message = FakeMessage()
        result = FakeResult(
            caption="Album caption",
            files=[FakeMedia("photo", "1.jpg"), FakeMedia("video", "2.mp4")],
        )
        await _send_result(message, result, "ActualBot")
        album = message.albums[0]
        self.assertEqual(len(album), 2)
        self.assertEqual(album[0].caption, "Album caption\n\nvia @ActualBot")
        self.assertEqual(album[1].caption, "")


if __name__ == "__main__":
    unittest.main()
