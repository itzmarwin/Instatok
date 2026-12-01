import unittest

from utils.captions import CAPTION_LIMIT, format_caption


class CaptionTests(unittest.TestCase):
    def test_short_caption_is_unchanged(self):
        self.assertEqual(
            format_caption("A short caption.", "MyBot"),
            "A short caption.\n\nvia @MyBot",
        )

    def test_empty_caption_still_has_branding(self):
        self.assertEqual(format_caption("", "MyBot"), "via @MyBot")
        self.assertEqual(format_caption(None, "MyBot"), "via @MyBot")

    def test_fallback_is_used_when_caption_is_empty(self):
        self.assertEqual(
            format_caption("", "MyBot", fallback="Fallback title"),
            "Fallback title\n\nvia @MyBot",
        )

    def test_exactly_limit_is_not_truncated(self):
        caption = "a" * CAPTION_LIMIT
        result = format_caption(caption, "MyBot")
        body, branding = result.split("\n\n")
        self.assertEqual(len(body), CAPTION_LIMIT)
        self.assertFalse(body.endswith("..."))
        self.assertEqual(branding, "via @MyBot")

    def test_over_limit_is_truncated_to_limit(self):
        caption = "a" * (CAPTION_LIMIT + 50)
        result = format_caption(caption, "MyBot")
        body, branding = result.split("\n\n")
        self.assertEqual(len(body), CAPTION_LIMIT)
        self.assertTrue(body.endswith("..."))
        self.assertEqual(body, "a" * (CAPTION_LIMIT - 3) + "...")
        self.assertEqual(branding, "via @MyBot")
        self.assertEqual(len(result), CAPTION_LIMIT + 2 + len("via @MyBot"))

    def test_multiline_caption_is_preserved(self):
        caption = "Line one\nLine two\n\nLine three"
        self.assertEqual(
            format_caption(caption, "MyBot"),
            caption + "\n\nvia @MyBot",
        )

    def test_duplicate_branding_is_not_added(self):
        self.assertEqual(
            format_caption("Hello\n\nvia @MyBot", "MyBot"),
            "Hello\n\nvia @MyBot",
        )
        self.assertEqual(
            format_caption("Hello\nvia @MyBot\n\nvia @MyBot", "MyBot").count("via @MyBot"),
            1,
        )

    def test_username_leading_at_is_removed(self):
        self.assertEqual(
            format_caption("Hello", "@MyBot"),
            "Hello\n\nvia @MyBot",
        )

    def test_no_username_keeps_plain_caption(self):
        self.assertEqual(format_caption("Hello", ""), "Hello")


if __name__ == "__main__":
    unittest.main()
