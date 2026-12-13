"""批量评教范围与同时启动、分组菜单改名的测试。"""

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
    QInputDialog,
    QMessageBox,
    QWidget,
)

from app.session import STATE_LOGGING, STATE_ONLINE  # noqa: E402
from app.storage import AccountStore  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


class _PlainEncryptor:
    def encrypt(self, data: bytes) -> bytes:
        return data

    def decrypt(self, blob: bytes) -> bytes:
        return blob


class _EvalSessionStub:
    """记录 start_evaluation / keep_alive 调用的轻量会话。"""

    def __init__(self, account_id: int, nickname: str) -> None:
        self.account_id = account_id
        self.nickname = nickname
        self.state = STATE_ONLINE
        self.task = None
        self.is_busy = False
        self.logged_in = True
        self.view = QWidget()
        self.started = 0
        self.alive = 0
        self.quiet = False

    def keep_alive(self) -> None:
        self.alive += 1

    def start_evaluation(self, auto_start: bool = True, quiet: bool = False) -> bool:
        self.started += 1
        self.quiet = quiet
        self.task = "评教"
        self.is_busy = True
        return True

    def stop_task(self) -> None:
        self.task = None
        self.is_busy = False

    def status_text(self) -> str:
        return "已登录"

    def status_kind(self) -> str:
        return "online"

    def update_identity(self, nickname: str, username: str) -> None:
        self.nickname = nickname

    def close(self) -> None:
        pass


class BatchEvalTest(unittest.TestCase):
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
        self.a = self.store.add_account("甲", "u1", "pw", group_id=self.group)
        self.b = self.store.add_account("乙", "u2", "pw")
        self.c = self.store.add_account("丙", "u3", "pw", )
        self.store.set_active_account_id(self.a)
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()

    def _sessions(self, **kwargs):
        stubs = {
            self.a: _EvalSessionStub(self.a, "甲"),
            self.b: _EvalSessionStub(self.b, "乙"),
            self.c: _EvalSessionStub(self.c, "丙"),
        }
        for account_id, changes in kwargs.items():
            for key, value in changes.items():
                setattr(stubs[int(account_id[1:])], key, value)
        return stubs

    def test_scope_reports_skipped_reasons(self) -> None:
        # 乙：有会话但没登录；丙：正在跑导出；甲：完全没开会话
        stubs = {
            self.b: _EvalSessionStub(self.b, "乙"),
            self.c: _EvalSessionStub(self.c, "丙"),
        }
        stubs[self.b].state = STATE_LOGGING
        stubs[self.c].is_busy = True
        stubs[self.c].task = "导出课表"
        with patch.dict(self.window._sessions, stubs, clear=True):
            targets, skipped = self.window._batch_eval_scope()
        self.assertEqual(targets, [])
        reasons = {name: reason for name, reason in skipped}
        self.assertEqual(reasons["甲"], "还没有打开会话")
        self.assertEqual(reasons["乙"], "未登录")
        self.assertIn("导出课表", reasons["丙"])

    def test_starts_all_targets_in_one_batch(self) -> None:
        stubs = {
            account_id: _EvalSessionStub(account_id, name)
            for account_id, name in ((self.a, "甲"), (self.b, "乙"), (self.c, "丙"))
        }
        with patch.dict(self.window._sessions, stubs, clear=True):
            with patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
            ):
                self.window._batch_evaluate()
            self._app.processEvents()
            started = [s.started for s in stubs.values()]
            alive = [s.alive for s in stubs.values()]
        self.assertEqual(started, [1, 1, 1], "三个账号应在同一批里全部启动")
        # 每个会话：启动前保活一次 + 全批启动后统一保活一次
        self.assertEqual(alive, [2, 2, 2], "启动前后都要保活")

    def test_batch_eval_scope_follows_selection(self) -> None:
        stubs = {
            account_id: _EvalSessionStub(account_id, name)
            for account_id, name in ((self.a, "甲"), (self.b, "乙"))
        }
        with patch.dict(self.window._sessions, stubs, clear=True):
            self.window._account_list.set_selection([self.b], emit=True)
            targets, _skipped = self.window._batch_eval_scope()
        self.assertEqual([s.account_id for s in targets], [self.b])

    def test_no_target_shows_reasons(self) -> None:
        with patch.dict(self.window._sessions, {}, clear=True):
            with patch.object(QMessageBox, "information") as info:
                self.window._batch_evaluate()
        self.assertTrue(info.called)
        text = info.call_args[0][2] if len(info.call_args[0]) > 2 else ""
        self.assertIn("还没有打开会话", text)

    def test_keep_background_tasks_alive_only_for_busy(self) -> None:
        stubs = {
            self.a: _EvalSessionStub(self.a, "甲"),
            self.b: _EvalSessionStub(self.b, "乙"),
        }
        stubs[self.a].task = "评教"
        with patch.dict(self.window._sessions, stubs, clear=True):
            self.window._keep_background_tasks_alive()
        self.assertEqual(stubs[self.a].alive, 1)
        self.assertEqual(stubs[self.b].alive, 0)


class GroupMenuTest(unittest.TestCase):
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
        self.store.add_account("甲", "u1", "pw", group_id=self.group)
        self.window = MainWindow(self.store)
        self.addCleanup(self.window.close)
        self.window.resize(900, 700)
        self.window.show()
        self._app.processEvents()
        self.tree = self.window._account_list

    def _trigger(self, menu, keyword: str) -> None:
        for action in menu.actions():
            if keyword in action.text():
                action.trigger()
                return
        raise AssertionError(f"菜单里没有「{keyword}」")

    def test_rename_action_renames_group(self) -> None:
        menu = self.window._build_group_menu(self.group)
        with patch.object(QInputDialog, "getText", return_value=("22级 · 软工", True)):
            self._trigger(menu, "重命名")
        self._app.processEvents()
        self.assertEqual(
            [g["name"] for g in self.store.list_groups()], ["22级 · 软工"]
        )
        header = self.tree.itemWidget(self.tree.topLevelItem(0), 0)
        self.assertEqual(header._name.text(), "22级 · 软工")

    def test_rename_cancel_keeps_name(self) -> None:
        menu = self.window._build_group_menu(self.group)
        with patch.object(QInputDialog, "getText", return_value=("", False)):
            self._trigger(menu, "重命名")
        self.assertEqual([g["name"] for g in self.store.list_groups()], ["22级"])

    def test_delete_action_confirms(self) -> None:
        menu = self.window._build_group_menu(self.group)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            self._trigger(menu, "删除")
        self._app.processEvents()
        self.assertEqual(self.store.list_groups(), [])


if __name__ == "__main__":
    unittest.main()
