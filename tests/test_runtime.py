"""Chromium 运行时参数测试。"""

from __future__ import annotations

import unittest

from app.runtime import BACKGROUND_FLAGS, merge_chromium_flags


class ChromiumFlagsTest(unittest.TestCase):
    def test_adds_flags_to_empty(self) -> None:
        merged = merge_chromium_flags("")
        for flag in BACKGROUND_FLAGS:
            self.assertIn(flag, merged.split())

    def test_preserves_existing_flags(self) -> None:
        merged = merge_chromium_flags("--no-sandbox --disable-gpu")
        flags = merged.split()
        self.assertIn("--no-sandbox", flags)
        self.assertIn("--disable-gpu", flags)
        for flag in BACKGROUND_FLAGS:
            self.assertIn(flag, flags)

    def test_idempotent(self) -> None:
        once = merge_chromium_flags("--no-sandbox")
        twice = merge_chromium_flags(once)
        self.assertEqual(once, twice)
        self.assertEqual(len(twice.split()), len(set(twice.split())))


if __name__ == "__main__":
    unittest.main()
