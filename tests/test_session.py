"""多会话辅助逻辑测试。"""

from __future__ import annotations

import unittest

from app.session import account_initial, build_login_script


class SessionHelpersTest(unittest.TestCase):
    def test_account_initial(self) -> None:
        self.assertEqual(account_initial("张传山"), "张")
        self.assertEqual(account_initial("ZQ"), "Z")
        self.assertEqual(account_initial("24176013"), "13")
        self.assertEqual(account_initial(""), "?")

    def test_login_script_contains_credentials(self) -> None:
        script = build_login_script("alice", "secret", None)
        self.assertIn('u.value="alice"', script)
        self.assertIn('hex2b64(rsa.encrypt("secret"))', script)
        self.assertIn("hidMm", script)
        self.assertIn("login_getPublicKey", script)
        self.assertIn("y&&null!==null", script)

    def test_login_script_with_captcha(self) -> None:
        script = build_login_script("alice", "secret", "1234")
        self.assertIn('y.value="1234"', script)


if __name__ == "__main__":
    unittest.main()
