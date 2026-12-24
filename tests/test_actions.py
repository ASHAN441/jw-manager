"""账号动作按钮（编辑 / 删除 / 复制 / 单账号操作）的行为测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QMessageBox,
    QWidget,
)

from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


class _PlainEncryptor:
    def encrypt(self, data: bytes) -> bytes:
        return data

    def decrypt(self, blob: bytes) -> bytes:
        return blob


class _SessionStub:
    def __init__(self, account_id: int, busy: bool = False) -> None:
        self.account_id = account_id
        self.nickname = f"账号{account_id}"
        self.username = f"u{account_id}"
        self.is_busy = busy
        self.task = "评教" if busy else None
        self.logged_in = True
        self.state = "online"
        self.view = QWidget()

    def status_text(self) -> str:
        return "已登录"

    def status_kind(self) -> str:
        return "online"

    def close(self) -> None:
        pass


class AccountActionTest(unittest.TestCase):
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
        self.group = self.store.create_group("22级")
        self.first = self.store.add_account("甲", "u1", "pw", group_id=self.group)
        self.second = self.store.add_account("乙", "u2", "pw")
        self.third = self.store.add_account("丙", "u3", "pw")
        self.store.set_active_account_id(self.first)
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()
        self.tree = self.window._account_list

    def test_csv_atomic_import(self):
        from app.security import EncryptionError
        path = Path(self._tmp.name) / "test.csv"
        header = "nickname,username,password\n"
        rows = "甲,u4,p4\n乙,u5,p5\n"
        with patch("app.ui.main_window.QFileDialog.getOpenFileName",
                   return_value=(str(path), "")), patch.object(
            QMessageBox, "critical"
        ) as error, patch.object(QMessageBox, "information"):
            path.write_text(header + rows + "丙,u6,", encoding="utf8")
            self.window._import_csv()
            self.assertEqual(len(self.store.list_accounts()), 3)
            path.write_text(header + rows + rows, encoding="gbk")
            with patch.object(self.store._encryptor, "encrypt",
                              side_effect=[b"p4", EncryptionError("failed")]):
                self.window._import_csv()
            self.assertEqual(error.call_count, 2)
            self.assertEqual(len(self.store.list_accounts()), 3)
            self.window._import_csv()
            self.assertEqual(len(self.store.list_accounts()), 5)
            self.assertIn("乙", [x["nickname"] for x in self.store.list_accounts()
                                if x["username"] == "u5"])

    def test_clipboard_expiry_preserves_later_copy(self):
        with patch.object(QApplication, "clipboard") as get_clipboard:
            clipboard = get_clipboard.return_value
            self.window._copy_to_clipboard("secret")
            clipboard.text.return_value = "other"
            self.window._clear_clipboard()
            clipboard.clear.assert_not_called()
            self.window._copy_to_clipboard("secret")
            clipboard.text.return_value = "secret"
            self.window._clear_clipboard()
            clipboard.clear.assert_called_once()
            self.window._copy_to_clipboard("secret")
            self.window._forget_copy()
            self.window._clear_clipboard()
            clipboard.clear.assert_called_once()

    def test_picked_prefers_selection_over_active(self) -> None:
        self.tree.set_selection([self.second], emit=True)
        self.assertEqual(self.window._picked_account_id("编辑"), self.second)

    def test_picked_falls_back_to_active(self) -> None:
        self.tree.clear_selection()
        self.assertEqual(self.window._picked_account_id("编辑"), self.first)

    def test_picked_rejects_multi_selection(self) -> None:
        self.tree.set_selection([self.first, self.second], emit=True)
        with patch.object(QMessageBox, "information") as info:
            picked = self.window._picked_account_id("编辑")
        self.assertIsNone(picked)
        self.assertTrue(info.called)

    def test_edit_credentials_invalidates_session_unless_busy(self):
        stub = _SessionStub(self.first, busy=True)
        stub.state = "online"
        self.window._sessions[self.first] = stub
        with patch("app.ui.main_window.AccountDialog") as dialog, patch.object(
            QMessageBox, "warning"
        ), patch.object(stub, "close") as close:
            dialog.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog.return_value.result = dict(nickname="甲", username="12345678",
                                              password="pw", notes="")
            self.window._edit_account()
            self.assertEqual(self.store.get_account(self.first)["username"], "u1")
            stub.is_busy = False
            self.window._edit_account()
            close.assert_called_once()
            self.assertNotIn(self.first, self.window._sessions)
            self.assertEqual(self.store.get_account(self.first)["username"], "12345678")

    def test_edit_uses_selected_account(self) -> None:
        self.tree.set_selection([self.second], emit=True)
        with patch(
            "app.ui.main_window.AccountDialog.exec",
            return_value=QDialog.DialogCode.Rejected,
        ) as opened:
            self.window._edit_account()
        self.assertEqual(opened.call_count, 1)

    def test_delete_single_account(self) -> None:
        self.tree.set_selection([self.second], emit=True)
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
        ):
            self.window._delete_account()
        self.assertEqual(
            sorted(a["nickname"] for a in self.store.list_accounts()), ["丙", "甲"]
        )

    def test_delete_multiple_accounts(self) -> None:
        self.tree.set_selection([self.second, self.third], emit=True)
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
        ):
            self.window._delete_account()
        self.assertEqual([a["nickname"] for a in self.store.list_accounts()], ["甲"])
        self.assertEqual(self.tree.selected_ids(), [])

    def test_delete_cancel_keeps_accounts(self) -> None:
        self.tree.set_selection([self.second], emit=True)
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.No
        ):
            self.window._delete_account()
        self.assertEqual(len(self.store.list_accounts()), 3)

    def test_delete_warns_about_running_tasks(self) -> None:
        sessions = {self.second: _SessionStub(self.second, busy=True)}
        with patch.dict(self.window._sessions, sessions, clear=True):
            captured: dict[str, str] = {}

            def fake_exec(box) -> int:
                captured["text"] = box.text()
                return int(QMessageBox.StandardButton.No)

            self.tree.set_selection([self.second], emit=True)
            with patch.object(QMessageBox, "exec", fake_exec):
                self.window._delete_account()
        self.assertIn("正在运行任务", captured.get("text", ""))

    def test_delete_closes_selected_session(self) -> None:
        stub = _SessionStub(self.second)
        with patch.dict(self.window._sessions, {self.second: stub}, clear=True):
            self.tree.set_selection([self.second], emit=True)
            with patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
            ):
                self.window._delete_account()
        self.assertNotIn(self.second, self.window._sessions)

    def test_copy_username_uses_selected(self) -> None:
        self.tree.set_selection([self.second], emit=True)
        with patch.object(QApplication, "clipboard") as clipboard:
            self.window._copy_username()
        clipboard.return_value.setText.assert_called_once_with("u2")

    def test_copy_rejects_multi_selection(self) -> None:
        self.tree.set_selection([self.first, self.second], emit=True)
        with patch.object(QMessageBox, "information") as info:
            with patch.object(QApplication, "clipboard") as clipboard:
                self.window._copy_password()
        self.assertTrue(info.called)
        self.assertFalse(clipboard.called)

    def test_actions_disabled_without_accounts(self) -> None:
        for account in self.store.list_accounts():
            self.store.delete_account(account["id"])
        self.window._refresh_accounts()
        for text in ("复制用户名", "复制密码", "编辑", "删除"):
            self.assertFalse(self.window._action_buttons[text].isEnabled(), text)

    def test_undo_ignored_while_typing_in_search(self) -> None:
        self.window._push_undo()
        depth = len(self.window._undo_stack)
        self.window._search.setFocus()
        self._app.processEvents()
        self.window._undo()
        self.assertEqual(len(self.window._undo_stack), depth)

    def test_delete_clears_undo_history(self) -> None:
        self.window._push_undo()
        self.tree.set_selection([self.second], emit=True)
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
        ):
            self.window._delete_account()
        self.assertEqual(self.window._undo_stack, [])

    def test_single_account_action_follows_selection(self) -> None:
        self.tree.set_selection([self.second], emit=True)
        self.window._follow_single_selection()
        self.assertEqual(self.window._active_account_id, self.second)

    def test_single_account_action_keeps_active_without_selection(self) -> None:
        self.tree.clear_selection()
        self.window._follow_single_selection()
        self.assertEqual(self.window._active_account_id, self.first)


if __name__ == "__main__":
    unittest.main()
