"""双账号换课窗口。关闭窗口只隐藏，任务由主窗口持有。"""
import json
import sqlite3
from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QDoubleSpinBox, QLineEdit,
    QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from ..swap import SwapJob


def label(text="", style=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setStyleSheet(style)
    return widget


def button(text, slot, primary=False):
    widget = QPushButton(text)
    widget.setAutoDefault(False)
    widget.clicked.connect(slot)
    if primary:
        widget.setObjectName("primary")
    return widget


class PairPanel(QWidget):
    def __init__(self, dialog, job):
        super().__init__()
        self.dialog, self.job = dialog, job
        root = QVBoxLayout(self)
        root.setSpacing(10)
        pair = QHBoxLayout()
        for i, name in enumerate(job.names):
            if i:
                pair.addWidget(label(" → "))
            pair.addWidget(label(("B　接收账号　" if i else "A　转出账号　") + name,
                                 "font-weight:bold;padding:13px;border-radius:8px;" +
                                 ("background:#e5f8f2;color:#087966" if i else
                                  "background:#edf4ff;color:#205ac8")), 1)
        root.addLayout(pair)
        row = QHBoxLayout()
        self.courses = QComboBox()
        self.courses.setMinimumWidth(220)
        self.course_filter = QLineEdit()
        self.course_filter.setPlaceholderText("输入课程名或课程号筛选")
        self.course_filter.textChanged.connect(self.filter_courses)
        root.addWidget(self.course_filter)
        self.check = button("检查目标班", self.inspect)
        self.start = button("开始换课", self.confirm, True)
        self.stop = button("停止本组", self.cancel)
        row.addWidget(label("转出课程"))
        row.addWidget(self.courses, 1)
        for w in (self.check, self.start, self.stop):
            row.addWidget(w)
        root.addLayout(row)
        options = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(["智能变速查询", "固定间隔查询"])
        self.mode.setCurrentIndex(1)
        self.mode.setToolTip("间隔从上轮查询结束起算，智能变速从 A 退选成功起计时。")
        self.seconds = QDoubleSpinBox()
        self.seconds.setDecimals(3)
        self.seconds.setRange(1, 600)
        self.seconds.setValue(job.fixed_seconds)
        self.seconds.setSuffix(" 秒")
        self.minutes = QDoubleSpinBox()
        self.minutes.setDecimals(3)
        self.minutes.setRange(1, 1440)
        self.minutes.setValue(30)
        self.minutes.setSuffix(" 分钟")
        self.forever = QCheckBox("持续等待")
        self.forever.setChecked(True)
        for widget in (label("查询策略"), self.mode, self.seconds, label("最长等待"),
                       self.minutes, self.forever):
            options.addWidget(widget)
        options.addStretch()
        root.addLayout(options)
        reference = QHBoxLayout()
        self.reference = QDoubleSpinBox()
        self.reference.setDecimals(3)
        self.reference.setRange(1, 2_147_483)
        self.reference.setValue(job.reference_seconds)
        self.reference.setSuffix(" 秒")
        reference.addWidget(label("放量参考窗口"))
        reference.addWidget(self.reference)
        reference.addWidget(label("只作时间对照，不会到点停止。"), 1)
        root.addLayout(reference)
        self.dynamic = QWidget()
        stage = QHBoxLayout(self.dynamic)
        stage.setContentsMargins(0, 0, 0, 0)
        self.bounds = QLineEdit(",".join(map(str, job.bounds)))
        self.delays = QLineEdit(",".join(map(str, job.delays)))
        for title, field in (("分界时间（秒）", self.bounds), ("各段间隔（秒）", self.delays)):
            stage.addWidget(label(title))
            stage.addWidget(field, 1)
            field.textChanged.connect(self.configure)
        root.addWidget(self.dynamic)
        self.invalid = ""
        self.reference.valueChanged.connect(self.configure)
        for field in (self.seconds, self.minutes, self.reference):
            field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.mode.currentIndexChanged.connect(self.configure)
        self.seconds.valueChanged.connect(self.configure)
        self.minutes.valueChanged.connect(self.configure)
        self.forever.toggled.connect(self.configure)
        self.status = label("", "font-size:15px;color:#174cae;font-weight:bold")
        self.risk = label("", "background:#fff5e2;color:#89550d;padding:10px;border-radius:6px")
        self.clock = label()
        self.log = QPlainTextEdit(readOnly=True)
        for w in (self.status, self.risk, self.clock, self.log):
            root.addWidget(w)
        self.courses.currentIndexChanged.connect(self.render)
        job.changed.connect(self.render)
        job.ended.connect(self.done)
        self.render()

    def configure(self):
        if self.job.started is not None or not self.job.active:
            return
        self.job.fixed_seconds = self.seconds.value() if self.mode.currentIndex() else None
        self.job.reference_seconds = self.reference.value()
        self.invalid = ""
        if self.job.fixed_seconds is None:
            try:
                bounds, delays = (tuple(float(v) for v in field.text().replace("，", ",").split(","))
                                  for field in (self.bounds, self.delays))
                if (len(delays) != len(bounds) + 1
                        or not all(1 <= v <= 2_147_483 for v in bounds)
                        or not all(1 <= v <= 600 for v in delays)
                        or any(a >= b for a, b in zip(bounds, bounds[1:]))):
                    raise ValueError
                self.job.bounds, self.job.delays = bounds, delays
            except ValueError:
                self.invalid = "分界时间须从小到大，间隔为 1–600 秒，比时间点多一项。请用逗号分隔。"
        self.job.max_minutes = None if self.forever.isChecked() else self.minutes.value()
        self.render()

    def filter_courses(self, text):
        key = text.strip().casefold()
        matches = []
        for i in range(self.courses.count()):
            visible = key in self.courses.itemText(i).casefold()
            self.courses.view().setRowHidden(i, not visible)
            if visible:
                matches.append(i)
        if self.courses.currentIndex() not in matches:
            self.courses.setCurrentIndex(matches[0] if matches else -1)
        self.render()

    def inspect(self):
        self.job.check(self.courses.currentIndex())

    def render(self):
        j = self.job
        if j.courses and not self.courses.count():
            self.courses.blockSignals(True)
            for c in j.courses:
                self.courses.addItem(c["title"] + " · " + c["code"])
            self.courses.blockSignals(False)
        ready = j.active and j.phase in ("选择课程", "待确认")
        self.courses.setEnabled(ready)
        self.course_filter.setEnabled(ready)
        self.check.setEnabled(ready and self.courses.currentIndex() >= 0)
        checked = self.check.isEnabled() and j.phase == "待确认" and j.course == j.courses[self.courses.currentIndex()]
        self.start.setEnabled(checked and not self.invalid)
        self.dynamic.setVisible(not self.mode.currentIndex())
        editable = j.active and j.started is None
        self.mode.setEnabled(editable)
        self.dynamic.setEnabled(editable)
        self.reference.setEnabled(editable)
        self.forever.setEnabled(editable)
        self.seconds.setEnabled(editable and bool(self.mode.currentIndex()))
        self.minutes.setEnabled(editable and not self.forever.isChecked())
        self.stop.setText("停止本组" if j.active else "关闭本组")
        details = ""
        if checked or j.started:
            details = f"　{j.course['num']} 班　最近查询 {j.capacity}　{j.summary}"
        self.status.setText(j.phase + details)
        if not j.active:
            message = j.logs[-1]
        elif checked:
            message = ("已有余量，先核实 B 选上再退 A。" if j.free_first else
                       f"当前满班，A 先退选，B 立即查询。{j.strategy()}。名额可能被其他人选走。")
            message += " 隐藏的时间冲突和资格限制以教务系统提交结果为准。"
        elif j.started:
            message = "任务独立运行中。停止不会撤销提交，请勿手动操作这两个账号的选课页面。"
        else:
            message = "仅支持通识选修课。检查不会退选。切换课程后请重新检查。"
        self.risk.setText(self.invalid if editable and self.invalid else message)
        self.clock.setText("运行日志　·　" + j.timing())
        lines = "\n".join(j.logs)
        if lines != getattr(self, "_log_text", ""):
            self._log_text = lines
            self.log.setPlainText(lines)
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def confirm(self):
        j = self.job
        if not self.start.isEnabled() or not j.active:
            return
        text = (f"A {j.names[0]} 退选，B {j.names[1]} 选入\n"
                f"{j.course['title']}（{j.course['code']}）\n{j.summary}\n\n"
                f"{self.risk.text()}\n退选后可能无法恢复。确认执行本组真实换课吗？")
        box = QMessageBox(QMessageBox.Icon.Warning, "确认真实换课", "",
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes and self.start.isEnabled():
            j.begin()

    def cancel(self):
        if self.job.active:
            self.job.stop()
        else:
            self.dialog.tabs.removeTab(self.dialog.tabs.indexOf(self))
            self.job.deleteLater()
            self.deleteLater()

    def done(self):
        self.render()
        self.dialog.save(self.job)
        self.dialog.refresh()


class SwapDialog(QDialog):
    def __init__(self, manager):
        super().__init__(manager)
        self.manager = manager
        self.store = manager._store
        self.setWindowTitle("双账号换课 · 教务系统管理器")
        self.resize(920, 610)
        self.setStyleSheet("""
            QDialog {background:#f3f6fb}
            QTabWidget::pane,QFrame#newGroup {background:white;border:1px solid #dfe6ef;border-radius:8px}
            QTabBar::tab {padding:9px 14px;background:#edf2fb;color:#4c637d}
            QTabBar::tab:selected {background:white;color:#087c70}
            QComboBox,QPlainTextEdit,QPushButton {background:white;border:1px solid #d6dfeb;
                border-radius:6px;padding:7px;color:#1b3049}
            QPushButton#primary {background:#087c70;color:white}
            QPushButton:disabled,QPushButton#primary:disabled {color:#8595aa;background:#edf1f6}
            QPlainTextEdit {background:#f7f9fc}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)
        self.heading = label("", "font-size:20px;font-weight:bold;color:#1b3049")
        root.addWidget(self.heading)
        root.addWidget(label("请先登录两个账号。每个账号只能参与一组，可连续添加多组。隐藏窗口后任务继续。"))
        bar = QFrame(objectName="newGroup")
        row = QHBoxLayout(bar)
        self.a, self.b = QComboBox(), QComboBox()
        self.lookup = QLineEdit()
        self.lookup.setPlaceholderText("接收人姓名或学号")
        self.lookup.setClearButtonEnabled(True)
        self.lookup.textChanged.connect(self.filter_receiver)
        row.addWidget(label("转出 A"))
        row.addWidget(self.a, 1)
        row.addWidget(button("对调", self.flip))
        row.addWidget(label("接收 B"))
        row.addWidget(self.lookup)
        row.addWidget(self.b, 1)
        row.addWidget(button("刷新账号", self.refresh))
        self.add = button("添加一组", self.create, True)
        row.addWidget(self.add)
        for combo in (self.a, self.b):
            combo.currentIndexChanged.connect(self.validate_pair)
        root.addWidget(bar)
        self.tabs = QTabWidget()
        self.history = QPlainTextEdit(readOnly=True)
        self.tabs.addTab(self.history, "历史记录")
        root.addWidget(self.tabs)
        self.hint = label("每组先检查，再单独确认。历史记录仅保存在本机，最多保留 50 组。")
        root.addWidget(self.hint)
        try:
            rows = json.loads(self.store.get_setting("swap_history", "[]"))
            self.records = [r for r in rows if isinstance(r, str)][:50] if isinstance(rows, list) else []
        except ValueError:
            self.records = []
        self.show_history()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_times)
        self.timer.setInterval(500)

    def showEvent(self, event):
        super().showEvent(event)
        self.update_times()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def panels(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count()-1)]

    def update_times(self):
        count = 0
        for p in self.panels():
            j = p.job
            count += int(j.active)
            self.tabs.setTabText(self.tabs.indexOf(p), f"#{j.pair[0].account_id} → #{j.pair[1].account_id} · {j.phase}")
            if j.active:
                p.clock.setText("运行日志　·　" + j.timing())
        self.heading.setText(f"双账号换课　·　{count} 组进行中")

    def validate_pair(self):
        a, b = self.a.currentData(), self.b.currentData()
        self.add.setEnabled(a is not None and b is not None and a != b)

    def filter_receiver(self, text):
        key = text.strip().casefold()
        valid = []
        for i in range(self.b.count()):
            session = self.manager._sessions.get(self.b.itemData(i))
            match = bool(session and key in f"{session.nickname} {session.username}".casefold())
            self.b.view().setRowHidden(i, not match)
            if match and self.b.itemData(i) != self.a.currentData():
                valid.append(i)
        if self.b.currentIndex() not in valid:
            self.b.setCurrentIndex(valid[0] if valid else -1)
        self.validate_pair()

    def refresh(self):
        self.lookup.clear()
        sessions = list(self.manager._sessions.values())
        busy = {s.username.strip().casefold() for s in sessions if s.is_busy}
        for w in (self.a, self.b):
            old = w.currentData()
            w.clear()
            for s in sessions:
                if s.logged_in and s.state == "online" and s.username.strip().casefold() not in busy:
                    w.addItem(f"#{s.account_id} {s.nickname} · {s.username[-4:]}", s.account_id)
            idx = w.findData(old)
            if idx >= 0:
                w.setCurrentIndex(idx)
        if self.a.currentData() == self.b.currentData() and self.b.count()>1:
            self.b.setCurrentIndex((self.a.currentIndex()+1)%self.b.count())
        self.validate_pair()
        self.update_times()

    def prefill(self, ids):
        # 仅定位账号，不自动创建组或提交。不可用时不回退到无关账号。
        for combo, account_id in zip((self.a, self.b), ids):
            combo.setCurrentIndex(combo.findData(account_id))
        valid = all(w.currentIndex() >= 0 for w in (self.a, self.b))
        self.validate_pair()
        self.hint.setText("已按左侧列表顺序填入，请核对 A 转出、B 接收。" if valid else
                          "选中账号尚未登录或正在执行任务。请先登录或结束任务，再刷新账号。")

    def flip(self):
        if not self.add.isEnabled():
            return
        self.lookup.clear()
        i = self.a.currentIndex()
        self.a.setCurrentIndex(self.b.currentIndex())
        self.b.setCurrentIndex(i)

    def create(self):
        if not self.add.isEnabled():
            return
        a, b = (self.manager._sessions.get(w.currentData()) for w in (self.a, self.b))
        if not a or not b:
            self.refresh()
            return
        j = SwapJob(self, a, b)
        try:
            j.reserve()
        except (ValueError, OSError) as exc:
            j.deleteLater()
            QMessageBox.warning(self, "无法添加", str(exc))
            return
        p = PairPanel(self, j)
        self.tabs.insertTab(self.tabs.count()-1, p, "读取中")
        self.tabs.setCurrentWidget(p)
        self.refresh()

    def save(self, job):
        title = datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "　" + " → ".join(job.names)
        self.records.insert(0, "\n".join([title,job.timing(),*job.logs]))
        del self.records[50:]
        self.show_history()
        try:
            self.store.set_setting("swap_history", json.dumps(self.records, ensure_ascii=False))
        except sqlite3.Error:
            self.hint.setText("历史记录写入失败，本次结果仅保留在窗口中。")

    def show_history(self):
        self.history.setPlainText("\n\n".join(self.records) or "暂无历史记录。添加一组后，在任务页选择 A 已选的课程。")

    def shutdown(self):
        self.timer.stop()
        for p in self.panels():
            p.job.stop("软件退出，结束本组")
        self.close()
