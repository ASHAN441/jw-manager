"""多选、批量移动、撤销与批量操作范围的测试。"""

from __future__ import annotations

import os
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
    QMessageBox,
    QTreeWidgetItem,
    QWidget,
)

from app.session import STATE_ONLINE  # noqa: E402
from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import (  # noqa: E402
    ACCOUNT_ROW_HEIGHT,
    GROUP_ROW_HEIGHT,
    AccountRow,
    AccountTree,
    GroupHeaderWidget,
    MainWindow,
)


class _PlainEncryptor:
    def encrypt(self, data: bytes) -> bytes:
        return data

    def decrypt(self, blob: bytes) -> str:
        return blob.decode("utf-8")


class _SessionStub:
    """只提供批量评教需要的字段，避免真的起 Chromium。"""

    def __init__(self, account_id: int, nickname: str = "") -> None:
        self.account_id = account_id
        self.nickname = nickname or str(account_id)
        self.state = STATE_ONLINE
        self.is_busy = False
        self.logged_in = True
        self.task = None
        self.view = QWidget()

    def status_text(self) -> str:
        return "已登录"

    def status_kind(self) -> str:
        return "online"

    def close(self) -> None:
        pass


class SelectionBoxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_box_hidden_until_hovered(self) -> None:
        row = AccountRow("张传山", "2023123456")
        self.assertTrue(row._sel_box.isHidden())
        row.set_hovered(True)
        self.assertFalse(row._sel_box.isHidden())
        row.set_hovered(False)
        self.assertTrue(row._sel_box.isHidden())

    def test_selected_box_stays_visible_without_hover(self) -> None:
        row = AccountRow("张传山", "2023123456")
        row.set_selected(True)
        self.assertFalse(row._sel_box.isHidden())
        self.assertTrue(row._sel_box._checked)
        row.set_selected(False)
        self.assertTrue(row._sel_box.isHidden())


class AccountTreeSelectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.tree = AccountTree()
        self.tree.resize(320, 320)
        self.tree.show()
        self._add_group(1, "22级", [11, 12, 13])
        self._add_group(2, "23级", [21, 22])
        self._app.processEvents()
        self.selection: list[list[int]] = []
        self.activations: list[int] = []
        self.drops: list[tuple[list[int], object, int]] = []
        self.tree.selection_changed.connect(self.selection.append)
        self.tree.account_activated.connect(self.activations.append)
        self.tree.accounts_dropped.connect(
            lambda ids, gid, index: self.drops.append((ids, gid, index))
        )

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
            row = AccountRow(f"账号{account_id}", f"u{account_id}")
            self.tree.setItemWidget(child, 0, row)

    def _rect(self, item: QTreeWidgetItem):
        return self.tree.visualItemRect(item)

    def _click(
        self,
        item: QTreeWidgetItem,
        *,
        x_offset: float = 90,
        modifiers=Qt.KeyboardModifier.NoModifier,
    ) -> None:
        rect = self._rect(item)
        pos = QPointF(rect.left() + x_offset, rect.center().y())
        for kind, buttons in (
            (QMouseEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
        ):
            event = QMouseEvent(
                kind,
                pos,
                self.tree.viewport().mapToGlobal(QPoint(int(pos.x()), int(pos.y()))),
                Qt.MouseButton.LeftButton,
                buttons,
                modifiers,
            )
            QApplication.sendEvent(self.tree.viewport(), event)
        self._app.processEvents()

    def test_click_inside_box_toggles_without_activating(self) -> None:
        item = self.tree.topLevelItem(0).child(0)
        self._click(item, x_offset=8)  # 落在勾选框区域
        self.assertEqual(self.tree.selected_ids(), [11])
        self.assertEqual(self.activations, [])

    def test_plain_click_activates_and_selects_single(self) -> None:
        item = self.tree.topLevelItem(0).child(1)
        self._click(item)
        self.assertEqual(self.tree.selected_ids(), [12])
        self.assertEqual(self.activations, [12])

    def test_ctrl_click_adds_to_selection(self) -> None:
        self._click(self.tree.topLevelItem(0).child(0))
        self._click(self.tree.topLevelItem(1).child(0), modifiers=Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.tree.selected_ids(), [11, 21])
        self.assertEqual(self.activations, [11])  # Ctrl 点不改当前账号

    def test_shift_click_selects_range(self) -> None:
        self._click(self.tree.topLevelItem(0).child(0))
        self._click(self.tree.topLevelItem(0).child(2), modifiers=Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.tree.selected_ids(), [11, 12, 13])

    def test_select_all_then_escape_clears(self) -> None:
        self.tree.select_all()
        self.assertEqual(len(self.tree.selected_ids()), 5)
        from PySide6.QtCore import QEvent  # noqa: PLC0415
        from PySide6.QtGui import QKeyEvent  # noqa: PLC0415

        QApplication.sendEvent(
            self.tree,
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
        )
        self.assertEqual(self.tree.selected_ids(), [])

    def test_drag_carries_whole_selection(self) -> None:
        self.tree.select_all()
        self._app.processEvents()
        item = self.tree.topLevelItem(0).child(0)
        rect = self._rect(item)
        x = rect.left() + 90
        start = rect.center().y()
        target = self._rect(self.tree.topLevelItem(1)).center().y() + 20
        for kind, y, buttons in (
            (QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseMove, start + 8, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseMove, target, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseButtonRelease, target, Qt.MouseButton.NoButton),
        ):
            event = QMouseEvent(
                kind,
                QPointF(x, y),
                self.tree.viewport().mapToGlobal(QPoint(int(x), int(y))),
                Qt.MouseButton.LeftButton,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(self.tree.viewport(), event)
        self._app.processEvents()
        self.assertEqual(len(self.drops), 1)
        ids, group_id, _index = self.drops[0]
        self.assertEqual(sorted(ids), [11, 12, 13, 21, 22])
        self.assertEqual(group_id, 2)


class MainWindowSelectionTest(unittest.TestCase):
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
        self.second = self.store.add_account("乙", "u2", "pw", group_id=self.group)
        self.third = self.store.add_account("丙", "u3", "pw")
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()
        self.tree = self.window._account_list

    def test_switch_keeps_rows_and_highlight(self) -> None:
        rows = self.window._rows.copy()
        for aid in (self.second, self.first):
            self.window._activate_account(aid, create=False)
            self.assertEqual(rows, self.window._rows)
            self.assertEqual([key for key, row in rows.items() if row._active], [aid])
            self.assertEqual(self.store.get_active_account_id(), aid)

    def test_hover_keeps_text_stationary(self) -> None:
        row = self.window._rows[self.first]
        row.set_hovered(False)
        self._app.processEvents()
        x = row._user.x()
        row.set_hovered(True)
        self._app.processEvents()
        self.assertEqual(row._user.x(), x)
        self.assertTrue(row._sel_box.sizePolicy().retainSizeWhenHidden())

    def test_move_selected_to_group_updates_store(self) -> None:
        self.tree.set_selection([self.first, self.third], emit=True)
        self.window._move_selected_to(None)
        self.assertIsNone(self.store.get_account(self.first)["group_id"])
        self.assertIsNone(self.store.get_account(self.third)["group_id"])
        self.assertEqual(
            [a["id"] for a in self.store.list_accounts_in_group(None)],
            [self.first, self.third],
        )

    def test_undo_restores_layout(self) -> None:
        before = self.window._store.layout_snapshot()
        self.tree.set_selection([self.first, self.second], emit=True)
        self.window._move_selected_to(None)
        self.assertIsNone(self.store.get_account(self.first)["group_id"])

        self.window._undo()
        after = self.window._store.layout_snapshot()
        self.assertEqual(before["accounts"], after["accounts"])

    def test_undo_without_history_is_safe(self) -> None:
        self.window._undo()
        self.assertIsNotNone(self.store.get_account(self.first))

    def test_selection_persists_after_refresh(self) -> None:
        self.tree.set_selection([self.first, self.second])
        self.window._refresh_accounts()
        self.assertEqual(sorted(self.tree.selected_ids()), [self.first, self.second])

    def test_selection_survives_move(self) -> None:
        self.tree.set_selection([self.first, self.second], emit=True)
        self.window._move_selected_to(None)
        self.assertEqual(sorted(self.tree.selected_ids()), [self.first, self.second])

    def test_offline_scope_follows_selection(self) -> None:
        self.assertEqual(len(self.window._offline_account_ids()), 3)
        self.tree.set_selection([self.first], emit=True)
        self.assertEqual(self.window._offline_account_ids(), [self.first])

    def test_batch_eval_scope_follows_selection(self) -> None:
        sessions = {
            account_id: _SessionStub(account_id)
            for account_id in (self.first, self.second, self.third)
        }
        with patch.dict(self.window._sessions, sessions, clear=True):
            self.assertEqual(len(self.window._batch_eval_targets()), 3)
            self.tree.set_selection([self.second], emit=True)
            targets = self.window._batch_eval_targets()
            self.assertEqual([s.account_id for s in targets], [self.second])

    def test_pair_shortcut_and_group_filter(self) -> None:
        self.tree.set_selection([self.first, self.second], emit=True)
        self.assertFalse(self.window._pair_button.isHidden())
        self.tree.clear_selection()
        self.assertTrue(self.window._pair_button.isHidden())
        self.window._search.setText("22级")
        self.window._refresh_accounts()
        self.assertEqual(self.tree.ordered_account_ids(), [self.first, self.second])

    def test_batch_labels_show_scope(self) -> None:
        self.assertIn("批量评教", self.window._batch_eval_button.text())
        self.tree.set_selection([self.first, self.second], emit=True)
        self.assertEqual(self.window._batch_eval_button.text(), "批量评教选中（2）")
        # 批量关闭不跟随选择，文案固定
        self.assertEqual(self.window._close_all_button.text(), "批量关闭会话")
        self.assertEqual(self.window._login_all_button.text(), "登录选中（2）")

    def test_close_all_ignores_selection(self) -> None:
        """批量关闭永远关掉所有已打开会话，多选不影响它。"""
        self.window._sessions = {
            self.first: _SessionStub(self.first, "甲"),
            self.third: _SessionStub(self.third, "丙"),
        }
        self.tree.set_selection([self.first], emit=True)
        with patch.object(self.window, "_show_toast"):
            with patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
            ):
                self.window._close_all_sessions()
        self.assertEqual(self.window._sessions, {})


if __name__ == "__main__":
    unittest.main()
