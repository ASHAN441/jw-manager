"""「批量关闭会话」按钮的确认文案与关闭行为测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import MainWindow, close_all_prompt  # noqa: E402


class _PlainEncryptor:
    """测试用加密器：直接透传明文，避免依赖 Windows DPAPI。"""

    def encrypt(self, text: str) -> bytes:
        return text.encode("utf-8")

    def decrypt(self, blob: bytes) -> str:
        return blob.decode("utf-8")


class _FakeSession:
    """不启动 Chromium 的会话替身，只实现批量关闭会用到的接口。"""

    def __init__(self, account_id: int, busy: bool = False) -> None:
        self.account_id = account_id
        self.is_busy = busy
        self.view = QWidget()
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_prompt_without_running_tasks() -> None:
    text, warned = close_all_prompt(3, 0)
    assert text == "将关闭 3 个会话并清除 Cookie，账号会保留。"
    assert warned is False
    assert "正在运行任务" not in text


def test_prompt_lists_busy_count() -> None:
    text, warned = close_all_prompt(3, 2)
    assert warned is True
    assert text.startswith("将关闭 3 个会话并清除 Cookie，账号会保留。")
    assert "其中 2 个正在运行任务，关闭会同时停止。" in text


def test_prompt_single_session() -> None:
    text, warned = close_all_prompt(1, 0)
    assert "将关闭 1 个会话并清除 Cookie" in text
    assert "账号会保留" in text
    assert warned is False


def test_prompt_counts_are_independent() -> None:
    text, warned = close_all_prompt(5, 5)
    assert warned is True
    assert "将关闭 5 个会话" in text
    assert "其中 5 个正在运行任务" in text


class CloseAllButtonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._store = AccountStore(
            Path(self._tmp.name) / "accounts.db", _PlainEncryptor()
        )
        self.addCleanup(self._store.close)
        self._window = MainWindow(self._store)
        self.addCleanup(self._window.close)

    def _install_fake_sessions(self) -> list[_FakeSession]:
        sessions = [_FakeSession(1), _FakeSession(2, busy=True)]
        self._window._sessions = {s.account_id: s for s in sessions}
        self._window._active_account_id = 1
        self._window._refresh_session_count()
        return sessions

    def test_button_exists_and_disabled_without_sessions(self) -> None:
        button = self._window._close_all_button
        self.assertEqual(button.text(), "批量关闭会话")
        self.assertEqual(button.objectName(), "danger")
        self.assertFalse(button.isEnabled())

    def test_button_enabled_when_sessions_open(self) -> None:
        self._install_fake_sessions()
        self.assertTrue(self._window._close_all_button.isEnabled())

    def test_confirm_closes_every_session(self) -> None:
        sessions = self._install_fake_sessions()
        self._window._batch_login_active = True
        self._window._batch_eval_active = True
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
        ):
            self._window._close_all_sessions()
        self.assertEqual(self._window._sessions, {})
        self.assertTrue(all(session.closed for session in sessions))
        self.assertIsNone(self._window._active_account_id)
        self.assertFalse(self._window._batch_login_active)
        self.assertFalse(self._window._batch_eval_active)
        self.assertFalse(self._window._close_all_button.isEnabled())

    def test_cancel_keeps_sessions(self) -> None:
        sessions = self._install_fake_sessions()
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.No
        ):
            self._window._close_all_sessions()
        self.assertEqual(len(self._window._sessions), 2)
        self.assertFalse(any(session.closed for session in sessions))


if __name__ == "__main__":
    unittest.main()
