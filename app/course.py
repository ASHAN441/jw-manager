"""按会话驱动选课。Qt 持有定时器，网页只执行单步操作。"""
from __future__ import annotations

import json
import sqlite3
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEngineScript

from .web import SYSTEM_URLS, course_url


CATEGORIES = ("主修课程", "通识选修课")


class CourseTask(QObject):
    changed = Signal()
    world = QWebEngineScript.ScriptWorldId.ApplicationWorld.value

    def __init__(self, session):
        super().__init__(session)
        self.session = session
        self.category = CATEGORIES[1]
        self.keyword = "网课"
        self.interval = 10
        self.auto = True
        self.goal = 1
        self.completed = 0
        self.round = 0
        self.status = "待启动"
        self.exact = False
        self.store = None
        self.logs = deque(maxlen=200)
        self.epoch = 0
        self.url = ""
        self.loading = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        self.watch = QTimer(self)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(lambda: self.finish("页面响应超时，请核对选课结果"))
        session.view.loadFinished.connect(self.loaded)
        session.view.loadStarted.connect(self.navigation)
        session.page.alert_received.connect(self.alert)

    @property
    def active(self):
        return self.session.task == "选课"

    def attach_store(self, store):
        self.store = store
        self.logs.extend(store.course_history(self.session.account_id, self.logs.maxlen))

    def note(self, message):
        entry = datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + message
        self.logs.appendleft(entry)
        if self.store is not None:
            try:
                self.store.record_course(self.session.account_id, entry)
            except sqlite3.Error as exc:
                self.logs.appendleft("记录保存失败：" + str(exc))
        if self.active:
            self.session._set_detail(message)
        self.changed.emit()

    def start(self):
        s = self.session
        self.keyword = self.keyword.strip()
        if (self.category not in CATEGORIES or not s.logged_in or s.is_busy or s.state != "online" or not self.keyword
                or (self.exact and self.goal != 1) or type(self.goal) is not int
                or not 1 <= self.goal <= 2_147_483_647
                or type(self.interval) not in (int, float) or not 1 <= self.interval <= 2_147_483):
            return False
        self.url = course_url(s.base_url)
        if self.url not in [course_url(url) for _, url in SYSTEM_URLS]:
            self.note("仅可在学校预设地址选课")
            return False
        try:
            source = Path(__file__).with_name("userscripts").joinpath("course.js").read_text("utf8")
        except OSError as exc:
            self.note(f"读取选课脚本失败：{exc}")
            return False
        self.completed = 0
        self.round = 0
        config = dict(category=self.category, exact=self.exact, goal=self.goal, keyword=self.keyword, interval=self.interval, auto=self.auto, url=self.url)
        self.setup = source + "\n(" + json.dumps(config) + ")"
        self.epoch += 1
        self.loading = True
        self.status = "加载中"
        s.task = "选课"
        s._emit_state("course", "打开自主选课")
        self.note(f"打开自主选课 · {self.category} · " + ("指定课程：" if self.exact else "关键词：") + self.keyword)
        self.watch.start(45000)
        s.view.load(QUrl(self.url))
        return True

    def navigation(self):
        if self.active and not self.loading:
            self.finish("页面重新加载，选课已停止")

    def on_page(self):
        current = QUrl(self.session.view.url())
        current.setFragment(None)
        return current == QUrl(self.url)

    def loaded(self, ok):
        if not self.active or not self.loading:
            return
        self.loading = False
        self.watch.stop()
        if not ok or not self.on_page() or not self.session.logged_in:
            self.finish("选课页面未就绪，请检查登录状态和选课时间")
            return
        self.status = "检查中"
        self.session.state_changed.emit(self.session.account_id)
        self.tick()

    def alert(self, message):
        if self.active and not self.loading:
            self.pause("网页提示，请核对：" + message[:120])

    def tick(self):
        if not self.active or self.status == "已暂停":
            return
        if not self.session.logged_in or not self.on_page():
            self.finish("登录失效或离开选课页面")
            return
        self.session.keep_alive()
        code = self.setup or "globalThis.synuCourseStep?.()"
        self.setup = None
        epoch = self.epoch
        self.watch.start(15000)
        self.session.page.runJavaScript(code, self.world, lambda raw: self.receive(epoch, raw))

    def receive(self, epoch, raw):
        if epoch != self.epoch or not self.active:
            return
        self.watch.stop()
        try:
            item = json.loads(raw)
            self.completed = int(item["completed"])
            self.round = int(item.get("round", self.round))
            kind, msg, delay = item["kind"], item["message"], round(item["delay"])
        except (TypeError, ValueError, KeyError):
            self.finish("脚本未返回结果，请检查页面后重新启动")
            return
        if kind == "pause":
            self.pause(msg)
        elif kind != "run":
            self.finish(msg, kind == "success")
        else:
            self.status = "等待重查" if item.get("retry") else "检查中"
            if msg:
                self.note(msg)
            self.timer.start(delay)

    def cancel(self):
        self.epoch += 1
        self.timer.stop()
        self.watch.stop()
        self.loading = False

    def pause(self, reason="手动暂停"):
        if not self.active or self.loading:
            return
        self.cancel()
        self.status = "已暂停"
        self.note(reason)
        self.session.state_changed.emit(self.session.account_id)

    def resume(self):
        if self.active and self.status == "已暂停":
            self.status = "检查中"
            self.note("继续检查")
            self.session.state_changed.emit(self.session.account_id)
            self.tick()

    def finish(self, msg="已停止后续检查", success=False):
        if not self.active:
            return
        self.cancel()
        self.status = "已选上" if success else "已停止"
        self.note(msg)
        self.session._finish_task("选课", success)
        self.changed.emit()
