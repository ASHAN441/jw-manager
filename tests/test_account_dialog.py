"""账号对话框的密码显示方式测试。"""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

from app.ui.main_window import AccountDialog  # noqa: E402


class AccountDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_password_is_visible(self) -> None:
        dialog = AccountDialog(None, "添加账号", initial={"password": "secret123"})
        try:
            self.assertEqual(dialog._password.echoMode(), QLineEdit.EchoMode.Normal)
            self.assertEqual(dialog._password.text(), "secret123")
            self.assertEqual(dialog._password.cursorPosition(), 0)
            self.assertFalse(dialog._password.isReadOnly())
        finally:
            dialog.close()

    def test_smart_detection_fills_fields(self) -> None:
        dialog = AccountDialog(None, "添加账号")
        try:
            dialog._smart_text.setPlainText(
                "学号：20240004\n密码：Xy7#kLm9\n姓名：张三"
            )
            dialog._detect()
            self.assertEqual(dialog._username.text(), "20240004")
            self.assertEqual(dialog._password.text(), "Xy7#kLm9")
            self.assertEqual(dialog._nickname.text(), "张三")
            self.assertTrue(dialog._ok_button.isEnabled())
        finally:
            dialog.close()

    def test_exclamation_preserved_on_accept(self) -> None:
        for password in ("Abc1234！", "Abc1234!", "Abc！1234!"):
            with self.subTest(password=password):
                dialog = AccountDialog(None, "添加账号")
                try:
                    dialog._smart_text.setPlainText(f"学号：20240004\n密码：{password}")
                    dialog._detect()
                    self.assertTrue(dialog._ok_button.isEnabled())
                    dialog._accept()
                    self.assertEqual(dialog.result["password"], password)
                finally:
                    dialog.close()

    def test_weak_password_disables_ok(self) -> None:
        dialog = AccountDialog(None, "添加账号")
        try:
            dialog._username.setText("20240004")
            dialog._password.setText("abc12345")
            dialog._validate()
            self.assertFalse(dialog._ok_button.isEnabled())
            self.assertEqual(
                dialog._check_labels["upper"].styleSheet(), dialog._CHECK_BAD
            )
            self.assertIn("缺少", dialog._pwd_hint.text())
        finally:
            dialog.close()

    def test_invalid_student_id_disables_ok(self) -> None:
        dialog = AccountDialog(None, "添加账号")
        try:
            dialog._username.setText("2417604")
            dialog._password.setText("Abc@1234")
            dialog._validate()
            self.assertFalse(dialog._ok_button.isEnabled())
            self.assertIn("8 位", dialog._id_hint.text())
        finally:
            dialog.close()

    def test_blank_nickname_uses_username(self) -> None:
        dialog = AccountDialog(
            None,
            "添加账号",
            initial={
                "username": "20240004",
                "password": "Abc@1234",
                "nickname": "",
                "notes": "",
            },
        )
        try:
            dialog._validate()
            self.assertTrue(dialog._ok_button.isEnabled())
            dialog._accept()
            self.assertIsNotNone(dialog.result)
            self.assertEqual(dialog.result["nickname"], "20240004")
            self.assertEqual(dialog.result["username"], "20240004")
        finally:
            dialog.close()

    def test_unchanged_weak_password_allowed(self) -> None:
        dialog = AccountDialog(
            None,
            "编辑账号",
            initial={
                "username": "20240004",
                "password": "old12345",
                "nickname": "旧账号",
                "notes": "",
            },
        )
        try:
            dialog._validate()
            self.assertTrue(dialog._ok_button.isEnabled())
            self.assertIn("原密码未修改", dialog._pwd_hint.text())
        finally:
            dialog.close()

    def test_duplicate_username_shows_hint(self) -> None:
        dialog = AccountDialog(
            None,
            "添加账号",
            existing_usernames={"20240004": "张三"},
        )
        try:
            dialog._username.setText("20240004")
            dialog._password.setText("Abc@1234")
            dialog._validate()
            self.assertIn("已存在", dialog._id_hint.text())
            self.assertIn("张三", dialog._id_hint.text())
            self.assertTrue(dialog._ok_button.isEnabled())
        finally:
            dialog.close()

    def test_duplicate_save_confirmation_can_cancel_or_continue(self) -> None:
        dialog = AccountDialog(
            None,
            "添加账号",
            initial={
                "username": "20240004",
                "password": "Abc@1234",
                "nickname": "新账号",
                "notes": "",
            },
            existing_usernames={"20240004": "张三"},
        )
        try:
            with patch.object(
                QMessageBox,
                "question",
                return_value=QMessageBox.StandardButton.No,
            ):
                dialog._accept()
            self.assertIsNone(dialog.result)

            with patch.object(
                QMessageBox,
                "question",
                return_value=QMessageBox.StandardButton.Yes,
            ):
                dialog._accept()
            self.assertIsNotNone(dialog.result)
            self.assertEqual(dialog.result["username"], "20240004")
        finally:
            dialog.close()


if __name__ == "__main__":
    unittest.main()
