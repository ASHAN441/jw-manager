"""多会话辅助逻辑测试。"""

from __future__ import annotations

import unittest

from unittest.mock import Mock, patch
from PySide6.QtCore import QUrl
from app.web import DEFAULT_LOGIN_URL, SYSTEM_URLS
from app.session import trusted_login_url
from app.session import AccountSession, account_initial, build_login_script


class SessionHelpersTest(unittest.TestCase):
    def test_requires_loaded_home_and_menu(self):
        session = Mock(_login_in_progress=True, base_url=DEFAULT_LOGIN_URL)
        session._during_login = lambda cb: AccountSession._during_login(session, cb)
        session._confirm_home = lambda url, ok: AccountSession._confirm_home(session, url, ok)
        for url in ("http://example.invalid/xtgl/index_initMenu.html",
                    DEFAULT_LOGIN_URL.replace("login_slogin", "error")):
            session.view.url.return_value = QUrl(url)
            AccountSession._on_url_changed(session, QUrl(url))
            AccountSession._poll_login_result(session)
        session.page.runJavaScript.assert_not_called()
        session.view.url.return_value = QUrl(DEFAULT_LOGIN_URL.replace(
            "login_slogin", "index_initMenu") + "?time=1")
        AccountSession._poll_login_result(session)
        callback = session.page.runJavaScript.call_args.args[1]
        callback(False)
        session._login_success.assert_not_called()
        callback(True)
        session._login_success.assert_called_once()

    def test_expired_captcha_and_old_callbacks_are_ignored(self):
        session = Mock(_login_in_progress=True, _attempt=1)
        callback = AccountSession._during_login(session, session.result)

        def retry(*args):
            session._attempt += 1
            return "1234", True

        with patch("app.session.QInputDialog.getText", side_effect=retry):
            AccountSession._after_captcha_probe(session, True, "u", "pw")
        callback("stale")
        session.result.assert_not_called()
        session.page.runJavaScript.assert_not_called()
        session._login_in_progress = False
        AccountSession._during_login(session, session.result)("timeout")
        session.result.assert_not_called()

    def test_only_intranet_presets_receive_credentials(self):
        for _, url in SYSTEM_URLS:
            self.assertTrue(trusted_login_url(QUrl(url + "?time=1#login")))
        for url in (DEFAULT_LOGIN_URL.replace(".cn/", ".cn.invalid/"),
                    DEFAULT_LOGIN_URL.replace(".cn/", ".cn:8080/"),
                    DEFAULT_LOGIN_URL + "/other", "file:///login_slogin.html"):
            self.assertFalse(trusted_login_url(QUrl(url)))
            session = Mock(base_url=DEFAULT_LOGIN_URL, _pending_login=("u", "pw"))
            session.view.url.return_value = QUrl(url)
            AccountSession._on_load_finished(session, True)
            session.page.runJavaScript.assert_not_called()
            session._login_failed.assert_called_once()

    def test_account_initial(self) -> None:
        self.assertEqual(account_initial("张三"), "张")
        self.assertEqual(account_initial("王五"), "王")
        self.assertEqual(account_initial("20240003"), "03")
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
