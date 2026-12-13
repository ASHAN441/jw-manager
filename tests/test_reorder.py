"""账号列表拖动排序的存储与交互测试。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QListWidgetItem,
)

from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import (  # noqa: E402
    AccountListWidget,
    MainWindow,
    _reordered_ids,
)


class _PlainEncryptor:
    def encrypt(self, data: bytes) -> bytes:
        return data

    def decrypt(self, blob: bytes) -> str:
        return blob.decode("utf-8")


class SortIndexStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._db = Path(self._tmp.name) / "accounts.db"
        self.store = AccountStore(self._db, _PlainEncryptor())
        self.addCleanup(self.store.close)

    def test_new_accounts_append_to_the_end(self) -> None:
        first = self.store.add_account("A", "ua", "pw")
        second = self.store.add_account("B", "ub", "pw")
        self.assertEqual([a["id"] for a in self.store.list_accounts()], [first, second])

    def test_reorder_persists(self) -> None:
        first = self.store.add_account("A", "ua", "pw")
        second = self.store.add_account("B", "ub", "pw")
        third = self.store.add_account("C", "uc", "pw")
        self.store.reorder_accounts([third, first, second])
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts()], [third, first, second]
        )
        # 重新打开连接后顺序仍然保持
        reopened = AccountStore(self._db, _PlainEncryptor())
        self.addCleanup(reopened.close)
        self.assertEqual(
            [a["id"] for a in reopened.list_accounts()], [third, first, second]
        )

    def test_new_account_goes_after_reordered_list(self) -> None:
        first = self.store.add_account("A", "ua", "pw")
        second = self.store.add_account("B", "ub", "pw")
        self.store.reorder_accounts([second, first])
        third = self.store.add_account("C", "uc", "pw")
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts()], [second, first, third]
        )

    def test_old_database_is_migrated(self) -> None:
        legacy = Path(self._tmp.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy))
        conn.executescript(
            """
            CREATE TABLE accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nickname TEXT NOT NULL,
                username TEXT NOT NULL,
                password_enc BLOB NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                last_used_at TEXT
            );
            """
        )
        for index in (1, 2, 3):
            conn.execute(
                "INSERT INTO accounts (nickname, username, password_enc, notes, created_at) "
                "VALUES (?, ?, ?, '', '2026-01-01')",
                (f"账号{index}", f"u{index}", b"pw"),
            )
        conn.commit()
        conn.close()

        store = AccountStore(legacy, _PlainEncryptor())
        self.addCleanup(store.close)
        accounts = store.list_accounts()
        # 老库没有 sort_index，迁移后按原 id 顺序
        self.assertEqual([a["nickname"] for a in accounts], ["账号1", "账号2", "账号3"])
        store.reorder_accounts([int(accounts[2]["id"]), int(accounts[0]["id"]), int(accounts[1]["id"])])
        self.assertEqual(
            [a["nickname"] for a in store.list_accounts()], ["账号3", "账号1", "账号2"]
        )


class ReorderedIdsTest(unittest.TestCase):
    def test_move_down(self) -> None:
        self.assertEqual(_reordered_ids([1, 2, 3, 4], 0, 2), [2, 1, 3, 4])

    def test_move_to_top(self) -> None:
        self.assertEqual(_reordered_ids([1, 2, 3, 4], 3, 0), [4, 1, 2, 3])

    def test_move_to_bottom(self) -> None:
        self.assertEqual(_reordered_ids([1, 2, 3, 4], 1, 4), [1, 3, 4, 2])

    def test_same_place_returns_none(self) -> None:
        self.assertIsNone(_reordered_ids([1, 2, 3, 4], 1, 1))
        self.assertIsNone(_reordered_ids([1, 2, 3, 4], 1, 2))
        self.assertIsNone(_reordered_ids([1, 2, 3, 4], -1, 0))


class AccountListDragTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.widget = AccountListWidget()
        self.widget.resize(300, 240)
        self.widget.setSpacing(3)
        for account_id in (1, 2, 3, 4):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, account_id)
            item.setSizeHint(QSize(0, 52))
            self.widget.addItem(item)
            row = QLabel(f"账号{account_id}")
            row.setFixedHeight(50)
            self.widget.setItemWidget(item, row)
        self.widget.show()
        self._app.processEvents()
        self.received: list[list[int]] = []
        self.widget.order_changed.connect(self.received.append)

    def tearDown(self) -> None:
        self.widget.close()

    def _y(self, row: int, delta: float = 0.0) -> float:
        rect = self.widget.visualItemRect(self.widget.item(row))
        return rect.center().y() + delta

    def _send(self, kind, y: float, buttons) -> None:
        pos = QPointF(20, y)
        event = QMouseEvent(
            kind,
            pos,
            self.widget.viewport().mapToGlobal(QPoint(20, int(y))),
            Qt.MouseButton.LeftButton,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(self.widget.viewport(), event)

    def _drag(self, from_row: int, to_y: float) -> None:
        start = self._y(from_row)
        self._send(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        self._app.processEvents()
        self._send(QMouseEvent.Type.MouseMove, start + 8, Qt.MouseButton.LeftButton)
        self._app.processEvents()
        self._send(QMouseEvent.Type.MouseMove, to_y, Qt.MouseButton.LeftButton)
        self._app.processEvents()
        self._send(QMouseEvent.Type.MouseButtonRelease, to_y, Qt.MouseButton.NoButton)
        self._app.processEvents()

    def test_drag_down_emits_new_order(self) -> None:
        self._drag(0, self._y(1) + 10)  # 插到第 2 行之后
        self.assertEqual(self.received, [[2, 1, 3, 4]])

    def test_drag_to_top_emits_new_order(self) -> None:
        self._drag(3, self._y(0) - 10)
        self.assertEqual(self.received, [[4, 1, 2, 3]])

    def test_tiny_move_is_not_a_drag(self) -> None:
        start = self._y(1)
        self._send(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseMove, start + 2, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseButtonRelease, start + 2, Qt.MouseButton.NoButton)
        self.assertEqual(self.received, [])

    def test_drag_disabled_while_searching(self) -> None:
        self.widget.set_drag_enabled(False)
        self._drag(0, self._y(3))
        self.assertEqual(self.received, [])

    def test_drop_in_place_does_not_emit(self) -> None:
        self._drag(1, self._y(1) + 2)
        self.assertEqual(self.received, [])

    def test_escape_cancels_drag(self) -> None:
        start = self._y(0)
        target = self._y(3)
        self._send(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseMove, start + 10, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseMove, target, Qt.MouseButton.LeftButton)
        QApplication.sendEvent(
            self.widget,
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Escape,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self._send(QMouseEvent.Type.MouseMove, target + 20, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseButtonRelease, target + 20, Qt.MouseButton.NoButton)
        self.assertEqual(self.received, [])
        self.assertTrue(self.widget.isEnabled())

    def test_release_outside_viewport_cancels(self) -> None:
        start = self._y(0)
        self._send(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseMove, start + 10, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseMove, self._y(2), Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseButtonRelease, -60, Qt.MouseButton.NoButton)
        self.assertEqual(self.received, [])


class MainWindowReorderScrollTest(unittest.TestCase):
    """拖完不该跳滚动位置：激活账号在列表末尾时最容易暴露。"""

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
        ids = [
            self.store.add_account(f"账号{index:02d}", f"u{index}", "pw")
            for index in range(1, 13)
        ]
        self.store.set_active_account_id(ids[-1])  # 激活最后一个账号
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()

    def test_reorder_keeps_scroll_position(self) -> None:
        bar = self.window._account_list.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0, "列表要能滚动才能验证这个问题")
        bar.setValue(0)
        self._app.processEvents()

        order = [account["id"] for account in self.store.list_accounts()]
        # 只把第一行挪到第三位，激活账号（末尾）位置不变：
        # 若刷新时滚到当前项，视图会跳到最下方，这里必须保持 0
        order.insert(2, order.pop(0))
        self.window._apply_account_order(order)
        self._app.processEvents()

        self.assertEqual(bar.value(), 0, "排序后视图不应滚动到激活账号所在位置")
        self.assertEqual(
            [account["id"] for account in self.store.list_accounts()], order
        )

    def test_reorder_keeps_middle_scroll_position(self) -> None:
        bar = self.window._account_list.verticalScrollBar()
        middle = bar.maximum() // 2
        bar.setValue(middle)
        self._app.processEvents()

        order = [account["id"] for account in self.store.list_accounts()]
        order = order[1:] + order[:1]
        self.window._apply_account_order(order)
        self._app.processEvents()

        self.assertEqual(bar.value(), middle)


if __name__ == "__main__":
    unittest.main()
