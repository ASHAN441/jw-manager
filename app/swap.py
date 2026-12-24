"""每对账号一个可取消的换课任务，所有页面动作由 Qt 串行驱动。"""
from __future__ import annotations

import json
from collections import deque
from datetime import datetime
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Qt
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript

from .web import SYSTEM_URLS, course_url


DEFAULT_BOUNDS = (10, 30, 120, 300)
DEFAULT_DELAYS = (1, 2, 3, 5, 10)


def smart_seconds(elapsed, bounds=DEFAULT_BOUNDS, delays=DEFAULT_DELAYS):
    for end, seconds in zip(bounds, delays):
        if elapsed < end:
            return seconds
    return delays[-1]


class SwapPage(QWebEnginePage):
    warning = Signal(str)

    def javaScriptAlert(self, origin, message):
        self.warning.emit(message)

    def javaScriptConfirm(self, origin, message):
        self.warning.emit(message)
        return False

    def createWindow(self, kind):
        return None


class SwapJob(QObject):
    changed = Signal()
    ended = Signal()

    def __init__(self, parent, a, b):
        super().__init__(parent)
        self.pair = (a, b)
        self.names = tuple(f"#{s.account_id} {s.nickname} · {s.username[-4:]}" for s in self.pair)
        self.urls = [course_url(s.base_url) for s in self.pair]
        self.pages = [None, None]
        self.active = False
        self.phase = "准备中"
        self.course = None
        self.courses = []
        self.capacity = ""
        self.summary = ""
        self.logs = deque(maxlen=200)
        self.round = self.count = self.serial = 0
        self.started = self.dropped = self.first = self.completed = self.finished = None
        self.submitted = self.selected = False
        self.fixed_seconds = 3
        self.bounds, self.delays = DEFAULT_BOUNDS, DEFAULT_DELAYS
        self.reference_seconds = 2000
        self.max_minutes = None
        self.errors = 0
        self.next_query = self.deadline = None
        self.timer = QTimer(self, singleShot=True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.watch = QTimer(self, singleShot=True)
        self.watch.timeout.connect(lambda: self.problem("等待超时，请核对登录、选课时段和已选列表", True))

    def strategy(self):
        mode = (f"固定 {self.fixed_seconds:g} 秒" if self.fixed_seconds else
                f"智能变速 · 分界 {self.bounds} 秒 · 间隔 {self.delays} 秒")
        limit = f"最长等待 {self.max_minutes} 分钟" if self.max_minutes else "持续等待"
        return mode + " · " + limit

    def expired(self):
        if self.deadline is not None and monotonic() >= self.deadline:
            self.stop("已达到最长等待时间，停止查询")
            return True
        return False

    def problem(self, message, transient=False):
        if not self.active:
            return
        # 仅重试退选后的只读查询。任何不明确的写入都不得重放。
        if transient and self.dropped and self.op == "query" and self.errors < 5:
            self.serial += 1
            self.watch.stop()
            self.timer.stop()
            self.errors += 1
            self.note(message)
            self.retry(reload=True)
        else:
            self.stop(message)

    def note(self, msg):
        self.logs.append(datetime.now().strftime("%H:%M:%S.%f")[:-3] + "  " + msg)
        for s in self.pair:
            if s.task == "换课":
                s._set_detail(msg)
        self.changed.emit()

    def reserve(self):
        a, b = self.pair
        if a.account_id == b.account_id or a.username.strip().casefold() == b.username.strip().casefold():
            raise ValueError("请选择两个不同的账号")
        allowed = {course_url(url) for _, url in SYSTEM_URLS}
        busy = {s.username.strip().casefold() for s in self.parent().manager._sessions.values() if s.is_busy}
        for s, url in zip(self.pair, self.urls):
            if url not in allowed or not s.logged_in or s.state != "online" or s.username.strip().casefold() in busy:
                raise ValueError("请使用学校预设地址，确认两个账号均已登录且未被其他任务占用")
        self.script = Path(__file__).with_name("userscripts").joinpath("swap.js").read_text("utf8")
        self.active = True
        for s in self.pair:
            s.swap_job = self
            s.task = "换课"
        for s in self.pair:
            s._emit_state("swap", "换课检查中")
        self.note("正在读取 A 账号可退选的教学班")
        self.request(0, "list", self.listed, reload=True)

    def listed(self, data):
        self.courses = data["courses"]
        if not self.courses:
            return self.stop("未找到可退选且有明确班号的课程")
        self.phase = "选择课程"
        self.note("请选择课程并检查 B 的通识选修课")
        self.watch.start(180000)

    def check(self, index):
        if not self.active or self.phase not in ("选择课程", "待确认") or not 0 <= index < len(self.courses):
            return
        self.course = self.courses[index]
        self.capacity = self.summary = ""
        self.phase = "检查中"
        self.note("B 正在按课程号查询 " + self.course["title"])
        self.request(1, "query", self.checked, reload=True)

    def checked(self, data):
        self.capacity = data["cap"]
        self.free_first = data["free"]
        self.summary = f'课程 {data["points"]} 学分 · B 已选 / 上限 {data["limit"]}'
        self.phase = "待确认"
        self.note("课程号、班号及教学班标识匹配 · " + self.capacity)
        self.watch.start(120000)

    def begin(self):
        if not self.active or self.phase != "待确认":
            return
        self.started = monotonic()
        self.phase = "复核中"
        self.note(self.strategy())
        self.note("重新核对 A 的已选列表和 B 的容量")
        self.request(0, "owned", lambda _: self.query(), reload=True)

    def query(self, reload=False):
        if self.expired():
            return
        self.next_query = None
        self.count += 1
        self.request(1, "query", self.queried, reload=reload)

    def queried(self, data):
        if self.expired():
            return
        self.errors = 0
        self.capacity = data["cap"]
        self.note(f"第 {self.count} 次查询 · {self.capacity} · 耗时 {monotonic()-self.query_start:.3f} 秒")
        if data["free"]:
            if self.first is None:
                self.first = monotonic()
            self.phase = "B 选课中"
            self.submitted = True
            self.note("发现余量，提交 B 选课")
            self.request(1, "select", self.selection)
        elif self.dropped:
            self.retry()
        elif self.free_first:
            self.stop("余量已变化，未退选，请重新检查")
        else:
            self.drop()

    def retry(self, reload=False):
        if self.expired():
            return
        self.phase = "重新加载" if reload else "等待余量"
        now = monotonic()
        delay = self.fixed_seconds or smart_seconds(now-self.dropped, self.bounds, self.delays)
        if self.errors:
            delay = max(delay, min(300, 30 * 2**(self.errors-1)))
        self.next_query = now + delay
        if self.deadline is not None and self.next_query >= self.deadline:
            self.next_query = self.deadline
            self.note("剩余等待时间不足一个查询间隔，到期自动停止")
        else:
            reason = "异常降频" if self.errors else "暂无余量"
            self.note(f"{reason}，{delay:g} 秒后重新查询")
        self.timer.start(max(1, round(1000*(self.next_query-now))))

    def selection(self, data):
        if data.get("lost"):
            self.submitted = False
            if not self.dropped:
                return self.stop("余量已用完，保留 A 的课程")
            self.note("名额已被占用，稍后重新查询")
            self.retry(reload=True)
            return
        self.request(1, "verifyB", self.enrolled, reload=True)

    def enrolled(self, _):
        self.selected = True
        self.completed = monotonic()
        self.note("B 已选列表确认选上目标班")
        if self.dropped:
            self.verify()
        else:
            self.drop()

    def drop(self):
        self.phase = "A 退选中"
        self.drop_sent = monotonic()
        self.note("提交 A 退选 · " + self.course["title"])
        self.request(0, "drop", self.released)

    def released(self, _):
        self.dropped = monotonic()
        self.note("A 页面反馈退选成功")
        if self.selected:
            self.verify()
        else:
            self.phase = "查询余量"
            if self.max_minutes:
                self.deadline = self.dropped + self.max_minutes*60
            self.query()

    def verify(self):
        self.phase = "核对结果"
        self.request(0, "verifyA", lambda _: self.request(
            1, "verifyB", lambda _: self.stop("换课完成", True), reload=True), reload=True)

    def valid(self, serial):
        if not self.active or self.serial != serial:
            return False
        if any(not s.logged_in or s.task != "换课" or s.swap_job is not self for s in self.pair):
            self.stop("账号状态变化")
            return False
        return True

    def request(self, side, op, callback, reload=False):
        if not self.valid(self.serial):
            return
        self.serial += 1
        serial = self.serial
        self.side, self.op, self.callback = side, op, callback
        if op == "query":
            self.round += 1
            self.query_start = monotonic()
        self.watch.start(30000)
        if not reload:
            self.tick()
            return
        old = self.pages[side]
        if old is not None:
            old.deleteLater()
        page = SwapPage(self.pair[side].profile, self)
        self.pages[side] = page

        def loaded(ok):
            if not self.valid(serial):
                return
            if not ok:
                self.problem("选课页加载失败", True)
            else:
                self.timer.start(400)

        page.loadFinished.connect(loaded)
        def warning(msg):
            if self.active and self.pages[side] is page and self.phase != "重新加载":
                transient = side == 1 and any(k in msg for k in ("频繁", "限流", "系统繁忙", "服务器繁忙", "429"))
                self.problem("网页提示：" + msg[:120], transient)
        page.warning.connect(warning)
        page.load(QUrl(self.urls[side]))

    def tick(self):
        if not self.valid(self.serial):
            return
        if self.phase in ("等待余量", "重新加载"):
            if self.expired():
                return
            if monotonic() < self.next_query:
                self.timer.start(max(1, round(1000*(self.next_query-monotonic()))))
                return
            reload = self.phase == "重新加载"
            self.phase = "查询余量"
            self.query(reload)
            return
        if self.op == "query" and self.expired():
            return
        page = self.pages[self.side]
        url = self.urls[self.side]
        current = QUrl(page.url())
        current.setFragment(None)
        if current != QUrl(url):
            return self.stop("登录已失效或已离开自主选课页")
        config = dict(url=url, op=self.op, course=self.course, round=self.round)
        code = "JSON.stringify(" + self.script + "\n(" + json.dumps(config) + "))"
        serial = self.serial
        page.runJavaScript(code, QWebEngineScript.ScriptWorldId.ApplicationWorld.value,
                           lambda raw: self.receive(serial, raw))

    def receive(self, serial, raw):
        if not self.valid(serial):
            return
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            if data.get("error"):
                self.problem(str(data["error"]), data.get("transient", False))
            elif data.get("wait"):
                self.timer.start(300)
            else:
                self.watch.stop()
                self.callback(data)
        except (TypeError, ValueError, KeyError, IndexError):
            self.stop("页面返回异常，请检查已选列表")

    def timing(self):
        if self.started is None:
            return "尚未提交"
        now = self.finished or monotonic()
        parts = [f"用时 {now-self.started:.1f} 秒", f"查询 {self.count} 次"]
        if self.active and self.next_query is not None:
            title = "距停止" if self.next_query == self.deadline else "下次查询"
            parts.append(f"{title} {max(0,self.next_query-now):.1f} 秒")
        if self.dropped is not None:
            parts.append(f"退选后 {now-self.dropped:.1f} 秒 / 参考 {self.reference_seconds:g} 秒")
        if self.first:
            parts.append(f"首次余量 +{self.first-self.started:.2f} 秒")
        if self.dropped and self.completed and self.completed > self.dropped:
            parts.append(f"退选至核实选上 {self.completed-self.dropped:.2f} 秒")
        return "　".join(parts)

    def stop(self, reason="已停止后续操作", success=False):
        if not self.active:
            return
        self.active = False
        self.serial += 1
        self.finished = monotonic()
        self.timer.stop()
        self.watch.stop()
        for page in self.pages:
            if page is not None:
                page.deleteLater()
        self.pages = [None, None]
        self.phase = "换课完成" if success else "已停止"
        self.note(reason)
        if self.started:
            a = "已退选" if self.dropped else ("提交后待核实" if hasattr(self, "drop_sent") else "未提交退选")
            b = "已选上" if self.selected else ("提交后待核实" if self.submitted else "未选上")
            self.note(f"A {a} · B {b}" + ("" if success else "，请核对教务系统，停止不会撤销提交"))
        for s in self.pair:
            if s.swap_job is self:
                s.swap_job = None
                s._finish_task("换课", success)
        self.ended.emit()
