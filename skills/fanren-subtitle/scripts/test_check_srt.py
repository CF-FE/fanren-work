import unittest

from check_srt import check


TEXT = "走吧。\n好！"
SRT = """1
00:00:00,000 --> 00:00:01,000
走吧。

2
00:00:01,000 --> 00:00:02,000
好！
"""


class SubtitleCheck(unittest.TestCase):
    def test_adjacent_and_rewrapped(self):
        subs = SRT.replace("走吧", "走\n吧").replace("\n", "\r\n")
        self.assertEqual(check(TEXT, subs, 2000), (2, 2000))

    def test_excerpt_bounds(self):
        excerpt = "1\n00:00:05,000 --> 00:00:07,000\n好！"
        self.assertEqual(check("好！", excerpt, 7000, 5000), (1, 7000))
        for start, end in [(5001, 7000), (5000, 6999), (5000, 5000), (-1, 7000)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                check("好！", excerpt, end, start)
        with self.assertRaisesRegex(ValueError, "越界"):
            check(TEXT, SRT, 7000, 5000)

    def test_invalid_inputs(self):
        for text, subs, end in [
            (TEXT, SRT.replace("！", "。"), 2000),
            (TEXT, SRT.replace("好！", "好！好！"), 2000),
            (TEXT, SRT.split("\n\n")[0], 2000),
            (TEXT, SRT.replace("\n2\n", "\n1\n"), 2000),
            (TEXT, SRT.replace("01,000 -->", "00,999 -->"), 2000),
            (TEXT, SRT.replace("02,000", "01,000"), 2000),
            (TEXT, SRT.replace("02,000", "60,000"), 2000),
            (TEXT, SRT, 1999),
            ("", "", 0),
        ]:
            with self.subTest(subs=subs, end=end), self.assertRaises(ValueError):
                check(text, subs, end)


if __name__ == "__main__":
    unittest.main()
