"""批量同时登录的编排测试（不启动真实浏览器）。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

from app.session import STATE_OFFLINE, STATE_ONLINE  # noqa: E402
from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


class _PlainEncryptor:
    def encrypt(self, data: bytes) -> bytes:
        return data

    def decrypt(self, blob: bytes) -> bytes:
        return blob


class _LoginSessionStub:
    def __init__(self, account_id: int, nickname: str) -> None:
        self.account_id = account_id
        self.nickname = nickname
        self.username = f"u{account_id}"
        self.state = STATE_OFFLINE
        self.logged_in = False
        self.is_busy = False
        self.task = None
        self.detail = ""
        self.view = QWidget()
        self.logins: list[str] = []

    def begin_login(self, username: str, password: str, base_url: str = "") -> bool:
        self.logins.append(username)
        self.state = "logging"
        return True

    def keep_alive(self) -> None:
        pass

    def status_text(self) -> str:
        return "登录中"

    def status_kind(self) -> str:
        return "logging"

    def update_identity(self, nickname: str, username: str) -> None:
        self.nickname = nickname

    def close(self) -> None:
        pass


class BatchLoginTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = AccountStore(
            Path(self._tmp.name) / "accounts.db", _PlainEncryptor()
        )
        self.addCleanup(self.store.close)
        self.ids = [
            self.store.add_account(name, f"u{index}", "pw")
            for index, name in enumerate(("甲", "乙", "丙"), start=1)
        ]
        self.store.set_active_account_id(self.ids[0])
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()
        self.stubs: dict[int, _LoginSessionStub] = {}
        # 窗口初始化时会给当前账号建真实会话，这里全部换成桩，避免真起浏览器
        self.window._sessions.clear()
        self.window._active_account_id = None
        self.window._ensure_session = self._fake_ensure_session

    def _fake_ensure_session(self, account_id: int):
        account = self.store.get_account(account_id)
        stub = _LoginSessionStub(account_id, str(account["nickname"]))
        self.stubs[account_id] = stub
        self.window._sessions[account_id] = stub
        return stub

    def _start_batch(self, selected: list[int] | None = None) -> None:
        if selected is not None:
            self.window._account_list.set_selection(selected, emit=True)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ), patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
        ):
            self.window._login_all()
        # 等错开的启动定时器跑完
        QTest.qWait(700)

    def test_all_selected_sessions_start_login_together(self) -> None:
        self._start_batch(self.ids)
        self.assertTrue(self.window._batch_login_active)
        self.assertEqual(sorted(self.window._batch_login_pending), sorted(self.ids))
        self.assertEqual(len(self.stubs), 3)
        for account_id in self.ids:
            self.assertEqual(len(self.stubs[account_id].logins), 1, account_id)

    def test_only_selected_accounts_are_opened(self) -> None:
        self._start_batch([self.ids[1]])
        self.assertEqual(sorted(self.stubs), [self.ids[1]])
        self.assertEqual(len(self.stubs[self.ids[1]].logins), 1)

    def test_success_reports_finish_batch(self) -> None:
        self._start_batch(self.ids)
        for account_id in self.ids:
            self.window._on_session_login_succeeded(account_id)
        QTest.qWait(500)
        self.assertFalse(self.window._batch_login_active)
        self.assertEqual(len(self.window._batch_login_results), 3)
        self.assertTrue(all(ok for _n, ok, _m in self.window._batch_login_results))

    def test_duplicate_signal_counted_once(self) -> None:
        self._start_batch(self.ids)
        self.window._on_session_login_succeeded(self.ids[0])
        self.window._on_session_login_succeeded(self.ids[0])
        self.assertEqual(len(self.window._batch_login_results), 1)
        self.assertTrue(self.window._batch_login_active)

    def test_failure_is_recorded_with_reason(self) -> None:
        self._start_batch(self.ids)
        self.window._on_session_login_failed(self.ids[0], "验证码不匹配")
        self.assertIn(
            ("甲", False, "验证码不匹配"), self.window._batch_login_results
        )

    def test_timeout_finishes_batch(self) -> None:
        self._start_batch(self.ids)
        with patch.object(QMessageBox, "warning") as warning:
            self.window._finish_batch_login()
        self.assertFalse(self.window._batch_login_active)
        reasons = {name: message for name, _ok, message in self.window._batch_login_results}
        self.assertEqual(set(reasons), {"甲", "乙", "丙"})
        self.assertTrue(all("超时" in m for m in reasons.values()))
        self.assertTrue(warning.called)

    def test_online_accounts_are_skipped(self) -> None:
        stub = self._fake_ensure_session(self.ids[0])
        stub.logged_in = True
        stub.state = STATE_ONLINE
        self._start_batch(self.ids)
        # 已登录的账号在挑目标时就被排除，不会重复登录
        self.assertEqual(stub.logins, [])
        self.assertNotIn(self.ids[0], self.window._batch_login_pending)
        self.assertEqual(sorted(self.window._batch_login_pending), sorted(self.ids[1:]))


if __name__ == "__main__":
    unittest.main()
