"""账号分组的存储、交互与主窗口集成测试。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtCore import QPoint, QPointF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QTreeWidgetItem,
)

from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import (  # noqa: E402
    ACCOUNT_ROW_HEIGHT,
    GROUP_ROW_HEIGHT,
    AccountTree,
    GroupHeaderWidget,
    MainWindow,
)


class _PlainEncryptor:
    def encrypt(self, data: bytes) -> bytes:
        return data

    def decrypt(self, blob: bytes) -> str:
        return blob.decode("utf-8")


class GroupStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._db = Path(self._tmp.name) / "accounts.db"
        self.store = AccountStore(self._db, _PlainEncryptor())
        self.addCleanup(self.store.close)

    def test_create_rename_reorder_groups(self) -> None:
        first = self.store.create_group("22级")
        second = self.store.create_group("23级")
        self.assertEqual([g["name"] for g in self.store.list_groups()], ["22级", "23级"])

        self.store.rename_group(second, "23级 · 计算机")
        self.assertEqual(
            [g["name"] for g in self.store.list_groups()], ["22级", "23级 · 计算机"]
        )

        self.store.reorder_groups([second, first])
        self.assertEqual(
            [g["id"] for g in self.store.list_groups()], [second, first]
        )

    def test_accounts_keep_group_order_and_ungrouped_last(self) -> None:
        group = self.store.create_group("22级")
        grouped = self.store.add_account("甲", "u1", "pw", group_id=group)
        loose = self.store.add_account("乙", "u2", "pw")
        self.assertEqual([a["id"] for a in self.store.list_accounts()], [grouped, loose])
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts_in_group(group)], [grouped]
        )
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts_in_group(None)], [loose]
        )

    def test_new_account_appends_inside_group(self) -> None:
        group = self.store.create_group("22级")
        first = self.store.add_account("甲", "u1", "pw", group_id=group)
        second = self.store.add_account("乙", "u2", "pw", group_id=group)
        other = self.store.add_account("丙", "u3", "pw")
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts_in_group(group)],
            [first, second],
        )
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts_in_group(None)], [other]
        )

    def test_delete_group_moves_accounts_to_ungrouped(self) -> None:
        group = self.store.create_group("22级")
        account = self.store.add_account("甲", "u1", "pw", group_id=group)
        moved = self.store.delete_group(group)
        self.assertEqual(moved, 1)
        self.assertEqual(self.store.list_groups(), [])
        self.assertIsNone(self.store.get_account(account)["group_id"])

    def test_set_account_group(self) -> None:
        group = self.store.create_group("22级")
        account = self.store.add_account("甲", "u1", "pw")
        self.store.set_account_group(account, group)
        self.assertEqual(self.store.get_account(account)["group_id"], group)
        self.store.set_account_group(account, None)
        self.assertIsNone(self.store.get_account(account)["group_id"])

    def test_legacy_database_gets_group_columns(self) -> None:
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
            INSERT INTO accounts (nickname, username, password_enc, created_at)
            VALUES ('老账号', 'u1', X'7077', '2026-01-01');
            """
        )
        conn.commit()
        conn.close()

        store = AccountStore(legacy, _PlainEncryptor())
        self.addCleanup(store.close)
        self.assertEqual(store.list_groups(), [])
        accounts = store.list_accounts()
        self.assertEqual(len(accounts), 1)
        self.assertIsNone(accounts[0]["group_id"])
        # 升级后仍可建组、把老账号放进去
        group = store.create_group("导入前")
        store.set_account_group(int(accounts[0]["id"]), group)
        self.assertEqual(
            [a["nickname"] for a in store.list_accounts_in_group(group)], ["老账号"]
        )


class AccountTreeDragTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.tree = AccountTree()
        self.tree.resize(320, 320)
        self.tree.show()
        self._add_group(1, "22级", [11, 12])
        self._add_group(2, "23级", [21])
        self._add_ungrouped([31])
        self._app.processEvents()

        self.account_drops: list[tuple[int, object, int]] = []
        self.group_drops: list[list[int]] = []
        self.tree.account_dropped.connect(
            lambda account_id, group_id, index: self.account_drops.append(
                (account_id, group_id, index)
            )
        )
        self.tree.group_dropped.connect(self.group_drops.append)

    def tearDown(self) -> None:
        self.tree.close()

    def _add_group(self, group_id: int, name: str, account_ids: list[int]) -> None:
        item = QTreeWidgetItem()
        item.setData(0, Qt.ItemDataRole.UserRole, group_id)
        item.setSizeHint(0, QSize(0, GROUP_ROW_HEIGHT))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.tree.addTopLevelItem(item)
        self.tree.setItemWidget(item, 0, GroupHeaderWidget(group_id, name, len(account_ids), 0))
        item.setExpanded(True)
        for account_id in account_ids:
            child = QTreeWidgetItem()
            child.setData(0, Qt.ItemDataRole.UserRole, account_id)
            child.setSizeHint(0, QSize(0, ACCOUNT_ROW_HEIGHT))
            child.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.addChild(child)
            self.tree.setItemWidget(child, 0, QLabel(f"账号{account_id}"))

    def _add_ungrouped(self, account_ids: list[int]) -> None:
        item = QTreeWidgetItem()
        item.setData(0, Qt.ItemDataRole.UserRole, -1)
        item.setSizeHint(0, QSize(0, GROUP_ROW_HEIGHT))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.tree.addTopLevelItem(item)
        self.tree.setItemWidget(item, 0, GroupHeaderWidget(None, "未分组", len(account_ids), 0))
        item.setExpanded(True)
        for account_id in account_ids:
            child = QTreeWidgetItem()
            child.setData(0, Qt.ItemDataRole.UserRole, account_id)
            child.setSizeHint(0, QSize(0, ACCOUNT_ROW_HEIGHT))
            child.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.addChild(child)
            self.tree.setItemWidget(child, 0, QLabel(f"账号{account_id}"))

    def _y(self, item: QTreeWidgetItem, delta: float = 0.0) -> float:
        return self.tree.visualItemRect(item).center().y() + delta

    def _send(self, kind, y: float, buttons) -> None:
        pos = QPointF(30, y)
        event = QMouseEvent(
            kind,
            pos,
            self.tree.viewport().mapToGlobal(QPoint(30, int(y))),
            Qt.MouseButton.LeftButton,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(self.tree.viewport(), event)

    def _drag(self, from_item: QTreeWidgetItem, to_y: float) -> None:
        start = self._y(from_item)
        self._send(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        self._app.processEvents()
        self._send(QMouseEvent.Type.MouseMove, start + 8, Qt.MouseButton.LeftButton)
        self._app.processEvents()
        self._send(QMouseEvent.Type.MouseMove, to_y, Qt.MouseButton.LeftButton)
        self._app.processEvents()
        self._send(QMouseEvent.Type.MouseButtonRelease, to_y, Qt.MouseButton.NoButton)
        self._app.processEvents()

    def test_drag_account_into_other_group(self) -> None:
        first_group = self.tree.topLevelItem(0)
        account = first_group.child(0)
        second_group = self.tree.topLevelItem(1)

        self._drag(account, self._y(second_group.child(0)) - 6)
        self.assertEqual(self.account_drops, [(11, 2, 0)])

    def test_drag_account_to_ungrouped(self) -> None:
        first_group = self.tree.topLevelItem(0)
        account = first_group.child(1)
        ungrouped = self.tree.topLevelItem(2)
        self._drag(account, self._y(ungrouped) + 12)
        self.assertEqual(len(self.account_drops), 1)
        self.assertIsNone(self.account_drops[0][1])
        self.assertEqual(self.account_drops[0][0], 12)

    def test_drag_group_reorders(self) -> None:
        first_group = self.tree.topLevelItem(0)
        second_group = self.tree.topLevelItem(1)
        self._drag(first_group, self._y(second_group, +30))
        self.assertEqual(self.group_drops, [[2, 1]])

    def test_drag_disabled_while_searching(self) -> None:
        self.tree.set_drag_enabled(False)
        first_group = self.tree.topLevelItem(0)
        self._drag(first_group.child(0), self._y(self.tree.topLevelItem(1)))
        self.assertEqual(self.account_drops, [])

    def test_escape_cancels_drag(self) -> None:
        first_group = self.tree.topLevelItem(0)
        account = first_group.child(0)
        start = self._y(account)
        self._send(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        self._send(QMouseEvent.Type.MouseMove, start + 10, Qt.MouseButton.LeftButton)
        self._send(
            QMouseEvent.Type.MouseMove,
            self._y(self.tree.topLevelItem(2)),
            Qt.MouseButton.LeftButton,
        )
        from PySide6.QtCore import QEvent  # noqa: PLC0415
        from PySide6.QtGui import QKeyEvent  # noqa: PLC0415

        QApplication.sendEvent(
            self.tree,
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Escape,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self._send(QMouseEvent.Type.MouseButtonRelease, self._y(self.tree.topLevelItem(2)), Qt.MouseButton.NoButton)
        self.assertEqual(self.account_drops, [])


class MainWindowGroupTest(unittest.TestCase):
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
        self.account = self.store.add_account(
            "张传山", "2023123456", "pw", group_id=self.group
        )
        loose = self.store.add_account("李雷", "2023987654", "pw")
        self.store.set_active_account_id(self.account)
        self.loose = loose
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()

    def test_tree_builds_groups_and_accounts(self) -> None:
        tree = self.window._account_list
        self.assertEqual(tree.topLevelItemCount(), 2)  # 22级 + 未分组
        self.assertEqual(tree.group_id_of(tree.topLevelItem(0)), self.group)
        self.assertIsNone(tree.group_id_of(tree.topLevelItem(1)))
        self.assertEqual(tree.topLevelItem(0).childCount(), 1)
        self.assertEqual(tree.topLevelItem(1).childCount(), 1)

    def test_account_dropped_moves_and_reorders(self) -> None:
        self.window._on_account_dropped(self.loose, self.group, 0)
        self.assertEqual(self.store.get_account(self.loose)["group_id"], self.group)
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts_in_group(self.group)],
            [self.loose, self.account],
        )

    def test_group_reorder_persists(self) -> None:
        second = self.store.create_group("23级")
        self.window._refresh_accounts()
        self.window._on_group_dropped([second, self.group])
        self.assertEqual(
            [g["id"] for g in self.store.list_groups()], [second, self.group]
        )

    def test_create_group(self) -> None:
        with patch("app.ui.main_window.QInputDialog.getText", return_value=("23级", True)):
            self.window._create_group()
        self.assertIn("23级", [g["name"] for g in self.store.list_groups()])

    def test_create_group_rejects_duplicate_name(self) -> None:
        with patch("app.ui.main_window.QInputDialog.getText", return_value=("22级", True)):
            with patch("app.ui.main_window.QMessageBox.information") as info:
                self.window._create_group()
        self.assertEqual(len(self.store.list_groups()), 1)
        self.assertTrue(info.called)

    def test_delete_group_keeps_accounts(self) -> None:
        with patch(
            "app.ui.main_window.QMessageBox.question",
            return_value=__import__("PySide6.QtWidgets", fromlist=["QMessageBox"]).QMessageBox.StandardButton.Yes,
        ):
            self.window._delete_group(self.group)
        self.assertEqual(self.store.list_groups(), [])
        self.assertIsNone(self.store.get_account(self.account)["group_id"])

    def test_delete_group_can_be_cancelled(self) -> None:
        from PySide6.QtWidgets import QMessageBox  # noqa: PLC0415

        with patch(
            "app.ui.main_window.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            self.window._delete_group(self.group)
        self.assertEqual(len(self.store.list_groups()), 1)
        self.assertEqual(self.store.get_account(self.account)["group_id"], self.group)

    def test_click_group_header_toggles_expand(self) -> None:
        tree = self.window._account_list
        header = tree.topLevelItem(0)
        self.assertTrue(header.isExpanded())
        start = tree.visualItemRect(header).center().y()
        for kind, buttons in (
            (QMouseEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
        ):
            event = QMouseEvent(
                kind,
                QPointF(60, start),
                tree.viewport().mapToGlobal(QPoint(60, int(start))),
                Qt.MouseButton.LeftButton,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(tree.viewport(), event)
        self._app.processEvents()
        self.assertFalse(header.isExpanded())

    def test_click_account_activates(self) -> None:
        tree = self.window._account_list
        item = tree.item_for_account(self.loose)
        self._app.processEvents()
        self.window._on_account_clicked(item)  # 激活是延后一拍的
        for _ in range(4):
            self._app.processEvents()
        self.assertEqual(self.window._active_account_id, self.loose)

    def test_mouse_click_account_activates_without_crash(self) -> None:
        tree = self.window._account_list
        item = tree.item_for_account(self.loose)
        y = tree.visualItemRect(item).center().y()
        for kind, buttons in (
            (QMouseEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
        ):
            event = QMouseEvent(
                kind,
                QPointF(80, y),
                tree.viewport().mapToGlobal(QPoint(80, int(y))),
                Qt.MouseButton.LeftButton,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(tree.viewport(), event)  # 换树期间访问已删 item 会抛错
        for _ in range(6):
            self._app.processEvents()
        self.assertEqual(self.window._active_account_id, self.loose)

    def test_search_keeps_only_matching_accounts(self) -> None:
        self.window._search.setText("李雷")
        self._app.processEvents()
        tree = self.window._account_list
        visible_groups = [
            tree.topLevelItem(i)
            for i in range(tree.topLevelItemCount())
            if not tree.topLevelItem(i).isHidden()
        ]
        self.assertEqual(len(visible_groups), 1)
        self.assertIsNone(tree.group_id_of(visible_groups[0]))
        self.assertFalse(tree._drag_enabled)


if __name__ == "__main__":
    unittest.main()
