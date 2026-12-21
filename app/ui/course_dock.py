"""主窗口共用一个可停靠面板，配置和任务由当前账号持有。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDockWidget, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)


class CourseDock(QDockWidget):
    def __init__(self, window):
        super().__init__("选课助手", window)
        self.manager = window
        self.task = None
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.setMinimumWidth(294)
        self.setStyleSheet("""
            QDockWidget {background:white; font-weight:600}
            QDockWidget::title {background:#eaf1ff;padding:10px;color:#174cae}
            QWidget#courseBody {background:white}
            QLabel#summary {background:#edf4ff;color:#174cae;padding:12px;border-radius:8px}
            QPlainTextEdit {background:#f6f9fd;border:1px solid #e2e8f0;border-radius:6px;
                            padding:5px;font-size:12px}
        """)
        body = QWidget()
        body.setObjectName("courseBody")
        self.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)
        top = QHBoxLayout()
        self.owner = QLabel()
        self.owner.setTextFormat(Qt.TextFormat.PlainText)
        self.owner.setMaximumWidth(165)
        self.detach = QPushButton("浮窗")
        self.detach.setStyleSheet("padding:5px 7px;")
        self.detach.clicked.connect(lambda: self.setFloating(not self.isFloating()))
        self.fold = QPushButton("收起")
        self.fold.setStyleSheet("padding:5px 7px;")
        self.fold.setToolTip("收起为小浮窗，后台任务继续运行")
        self.fold.clicked.connect(self.collapse)
        top.addWidget(self.owner, 1)
        top.addWidget(self.detach)
        top.addWidget(self.fold)
        layout.addLayout(top)
        self.content = QWidget()
        layout.addWidget(self.content)
        box = QVBoxLayout(self.content)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.summary)
        box.addWidget(QLabel("通识选修课  ·  课程名称包含"))
        self.key = QLineEdit()
        self.key.setMaxLength(48)
        self.key.setPlaceholderText("例如：网课")
        box.addWidget(self.key)
        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("本次新增课程"), 1)
        self.goal = QComboBox()
        self.goal.addItems(["1 门", "2 门"])
        self.goal.activated.connect(self.edit)
        target_row.addWidget(self.goal)
        box.addLayout(target_row)
        box.addWidget(QLabel("每轮检查间隔"))
        self.delay = QComboBox()
        for seconds in (10, 20, 30):
            self.delay.addItem(f"{seconds} 秒", seconds)
        box.addWidget(self.delay)
        self.auto = QCheckBox("自动确认选课弹窗")
        box.addWidget(self.auto)
        buttons = QHBoxLayout()
        self.go = QPushButton("开始选课")
        self.go.setObjectName("primary")
        self.stop = QPushButton("停止")
        self.stop.setObjectName("danger")
        buttons.addWidget(self.go, 1)
        buttons.addWidget(self.stop)
        box.addLayout(buttons)
        tip = QLabel("达到目标即停。切换账号或关闭面板后仍会继续。停止不能撤回已提交的选课。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#64748b;font-size:12px")
        box.addWidget(tip)
        row = QHBoxLayout()
        row.addWidget(QLabel("运行记录"), 1)
        clear = QPushButton("清空")
        clear.clicked.connect(self.clear)
        row.addWidget(clear)
        box.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(80)
        box.addWidget(self.log, 1)
        self.key.textEdited.connect(self.edit)
        self.auto.clicked.connect(self.edit)
        self.delay.activated.connect(self.edit)
        self.go.clicked.connect(self.action)
        self.stop.clicked.connect(self.halt)
        self.topLevelChanged.connect(self.dock_changed)
        self.bind(None)

    def collapse(self):
        if self.content.isHidden():
            self.content.show()
            self.fold.setText("收起")
            self.resize(320, 600)
        else:
            self.setFloating(True)
            self.content.hide()
            self.fold.setText("展开")
            self.resize(300, 66)

    def dock_changed(self, floating):
        self.detach.setText("停靠" if floating else "浮窗")
        if not floating:
            self.content.show()
            self.fold.setText("收起")

    def bind(self, session):
        task = getattr(session, "course", None)
        if task is not self.task:
            if self.task:
                self.task.changed.disconnect(self.refresh)
            self.task = task
            if task:
                task.changed.connect(self.refresh)
            self.key.setText(task.keyword if task else "网课")
            self.delay.setCurrentIndex(self.delay.findData(task.interval if task else 10))
            self.goal.setCurrentIndex(task.goal - 1 if task else 0)
            self.auto.setChecked(task.auto if task else True)
        self.refresh()

    def edit(self):
        if self.task and not self.task.active:
            self.task.keyword = self.key.text().strip()
            self.task.interval = self.delay.currentData()
            self.task.goal = self.goal.currentIndex() + 1
            self.task.auto = self.auto.isChecked()
            self.refresh()

    def refresh(self):
        t = self.task
        active = bool(t and t.active)
        ready = bool(t and t.session.logged_in and not t.session.is_busy)
        self.owner.setText(t.session.nickname if t else "未打开会话")
        self.owner.setToolTip(self.owner.text())
        status = t.status if t else "待登录"
        self.setWindowTitle("选课助手 · " + status)
        msg = "请先登录左侧账号"
        if t and t.session.logged_in:
            msg = "当前账号正在执行其他任务" if not (ready or active) else (
                t.logs[0][9:] if t.logs else "按页面顺序检查，跳过满班")
        if t and active:
            status += f" · 本次已选 {t.completed}/{t.goal} 门"
        self.summary.setText(status + "\n" + msg[:75])
        for widget in (self.key, self.delay, self.goal, self.auto):
            widget.setEnabled(ready)
        self.go.setEnabled(bool((active and not t.loading) or (ready and t.keyword)))
        self.go.setText(("继续" if t.status == "已暂停" else "暂停") if active else "开始选课")
        self.stop.setEnabled(active)
        self.log.setPlainText("\n".join(t.logs) if t else "")

    def clear(self):
        if self.task:
            self.task.logs.clear()
            self.refresh()

    def halt(self):
        if self.task:
            self.task.finish()

    def action(self):
        t = self.task
        if not t:
            return
        if t.active:
            if t.status == "已暂停":
                t.resume()
            else:
                t.pause()
            return
        account = t.session
        identity = account.username
        mode = "自动确认选课弹窗" if t.auto else "弹窗由你确认，网页也可能直接提交"
        answer = QMessageBox.question(
            self, "启动选课助手？",
            f"账号　{account.nickname}（{identity}）\n通识选修课名称包含「{t.keyword}」\n"
            f"每轮间隔 {t.interval} 秒，{mode}。\n\n"
            f"将打开自主选课并真实点击选课，本次新增 {t.goal} 门后停止。切换账号后仍会运行。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (answer == QMessageBox.StandardButton.Yes and self.task is t
                and self.manager._active_session() is account and account.username == identity):
            if not t.start():
                self.refresh()
