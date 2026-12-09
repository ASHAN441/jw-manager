"""账号对话框的密码显示方式测试。"""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
