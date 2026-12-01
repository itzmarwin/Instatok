import unittest

from utils.messages import GROUP_START, PRIVATE_START, start_keyboard


class MessageTests(unittest.TestCase):
    def test_private_start_text(self):
        self.assertTrue(PRIVATE_START.startswith("Hey, welcome!"))
        self.assertIn("You can send me any Instagram or TikTok link", PRIVATE_START)
        self.assertIn("Just send a link to get started.", PRIVATE_START)

    def test_group_start_text(self):
        self.assertTrue(GROUP_START.startswith("Hey everyone!"))
        self.assertIn("No need to tag or mention me.", GROUP_START)

    def test_start_keyboard(self):
        keyboard = start_keyboard(
            "https://t.me/SupportGroup",
            "https://t.me/UpdatesChannel",
        )
        row = keyboard.inline_keyboard[0]
        self.assertEqual([button.text for button in row], ["Support", "Updates"])
        self.assertEqual(row[0].url, "https://t.me/SupportGroup")
        self.assertEqual(row[1].url, "https://t.me/UpdatesChannel")


if __name__ == "__main__":
    unittest.main()
