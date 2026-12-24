"""主窗口共用一个可停靠面板，配置和任务由当前账号持有。"""
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (
    QTabBar, QDialog, QInputDialog, QCheckBox, QDoubleSpinBox, QSpinBox, QFileDialog, QDockWidget, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)


from ..course import CATEGORIES


class CourseDock(QDockWidget):
    def __init__(self, window):
        super().__init__("选课助手", window)
        self.manager = window
        self.task = None
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.setMinimumWidth(310)
        self.setStyleSheet("""
            QDockWidget {background:white; font-weight:600}
            QDockWidget::title {background:#e5f6f2;padding:10px;color:#087c70}
            QWidget#courseBody {background:white}
            QLabel#summary {background:#edf8f6;color:#087c70;padding:12px;border-radius:8px}
            QPlainTextEdit {background:#f6f9fd;border:1px solid #e2e8f0;border-radius:6px;
                            padding:5px;font-size:12px}
        """)
        body = QWidget()
        body.setObjectName("courseBody")
        self.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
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
        box.setSpacing(6)
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.summary)
        row = QHBoxLayout()
        self.exact = QCheckBox("指定完整课名")
        self.exact.clicked.connect(self.edit)
        self.pick = QPushButton("从本页选课名")
        self.pick.clicked.connect(self.pick_course)
        row.addWidget(self.exact)
        row.addWidget(self.pick)
        self.category = QTabBar()
        self.category.setExpanding(True)
        self.category.setStyleSheet("""
            QTabBar::tab {background:#edf2fa;color:#43526b;padding:8px;border-radius:5px}
            QTabBar::tab:selected {background:#087c70;color:white;font-weight:600}
        """)
        for label in CATEGORIES:
            self.category.addTab(label)
        self.category.setCurrentIndex(1)
        self.category.currentChanged.connect(self.change_category)
        box.addWidget(self.category)
        box.addLayout(row)
        self.key = QLineEdit()
        self.key.setMaxLength(1024)
        self.key.setPlaceholderText("例如：网课")
        box.addWidget(self.key)
        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("本次新增课程"), 1)
        self.goal = QSpinBox()
        self.goal.setRange(1, 2_147_483_647)
        self.goal.setSuffix(" 门")
        self.goal.setAccessibleName("本次新增门数")
        self.goal.setToolTip("手动填写正整数。指定完整课名时只选一门。")
        self.goal.valueChanged.connect(self.edit)
        target_row.addWidget(self.goal)
        box.addLayout(target_row)
        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("每轮重查间隔"), 1)
        self.delay = QDoubleSpinBox()
        self.delay.setDecimals(3)
        self.delay.setToolTip("每轮完成后等待的秒数，可直接输入，最小 1 秒")
        self.delay.setRange(1, 2_147_483)
        self.delay.setValue(10)
        self.delay.setAccessibleName("每轮重查间隔")
        self.delay.setSuffix(" 秒")
        for field in (self.goal, self.delay):
            field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        interval_row.addWidget(self.delay)
        box.addLayout(interval_row)
        self.auto = QCheckBox("自动确认选课弹窗")
        self.auto.setChecked(True)
        box.addWidget(self.auto)
        buttons = QHBoxLayout()
        self.go = QPushButton("开始循环选课")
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
        row.addWidget(QLabel("运行记录 · 最近 200 条"), 1)
        self.history = QPushButton("全部记录")
        self.history.clicked.connect(self.show_history)
        row.addWidget(self.history)
        box.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(80)
        box.addWidget(self.log, 1)
        self.key.textEdited.connect(self.edit)
        self.auto.clicked.connect(self.edit)
        self.delay.valueChanged.connect(self.edit)
        self.go.clicked.connect(self.action)
        self.stop.clicked.connect(self.halt)
        self.topLevelChanged.connect(self.dock_changed)
        self._last_log = ""
        self.countdown = QLabel()
        self.countdown.setStyleSheet("color:#087c70;font-weight:600")
        box.insertWidget(1, self.countdown)
        self.clock = QTimer(self, interval=250)
        self.clock.timeout.connect(self.update_clock)
        self.visibilityChanged.connect(self._show_clock)
        self.bind(None)

    def _show_clock(self, visible):
        if visible:
            self.update_clock()
            self.clock.start()
        else:
            self.clock.stop()

    def update_clock(self):
        t = self.task
        waiting = t and t.active and t.status == "等待重查" and t.timer.isActive()
        self.countdown.setVisible(bool(waiting))
        if waiting:
            self.countdown.setText(f"下轮查询还需 {t.timer.remainingTime()/1000:.1f} 秒")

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
            self.category.setCurrentIndex(CATEGORIES.index(task.category) if task else 1)
            self.exact.setChecked(bool(task and task.exact))
            self.key.setText(task.keyword if task else "网课")
            with QSignalBlocker(self.delay), QSignalBlocker(self.goal):
                self.delay.setValue(task.interval if task else 10)
                self.goal.setValue(task.goal if task else 1)
            self.auto.setChecked(task.auto if task else True)
        self.refresh()

    def change_category(self, index):
        t = self.task
        if t and not t.active and t.category != CATEGORIES[index]:
            t.category = CATEGORIES[index]
            self.key.clear()
            self.edit()

    def edit(self):
        if self.task and not self.task.active:
            self.task.exact = self.exact.isChecked()
            if self.task.exact:
                with QSignalBlocker(self.goal):
                    self.goal.setValue(1)
            self.task.keyword = self.key.text().strip()
            self.task.interval = self.delay.value()
            self.task.goal = self.goal.value()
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
                t.logs[0].split(" ", 2)[-1] if t.logs else "按页面顺序检查，跳过满班")
        if t and active:
            status += f" · 第 {t.round} 轮 · 已选 {t.completed}/{t.goal} 门"
        self.summary.setText(status + "\n" + msg[:75])
        for widget in (self.category, self.key, self.delay, self.exact, self.pick, self.auto):
            widget.setEnabled(ready)
        self.history.setEnabled(bool(t))
        self.goal.setEnabled(ready and not self.exact.isChecked())
        self.key.setPlaceholderText("输入完整课程名称" if self.exact.isChecked() else "输入课程名称关键词")
        self.go.setEnabled(bool((active and not t.loading) or (ready and t.keyword)))
        self.go.setText(("继续" if t.status == "已暂停" else "暂停") if active else "开始循环选课")
        self.stop.setEnabled(active)
        self.update_clock()
        text = "\n".join(t.logs) if t else ""
        if text != self._last_log:
            self._last_log = text
            self.log.setPlainText(text)

    def show_history(self):
        t = self.task
        if not t:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(t.session.nickname + " · 全部选课记录")
        dialog.resize(680, 500)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText("\n".join(t.store.course_history(t.session.account_id)))
        layout = QVBoxLayout(dialog)
        layout.addWidget(view)
        export = QPushButton("导出全部记录")
        layout.addWidget(export)

        def save():
            path, _ = QFileDialog.getSaveFileName(dialog, "导出选课记录", "选课记录.txt", "文本 (*.txt)")
            if path:
                try:
                    Path(path).write_text(view.toPlainText(), encoding="utf-8-sig")
                except OSError as exc:
                    QMessageBox.warning(dialog, "导出失败", str(exc))
        export.clicked.connect(save)
        dialog.exec()

    def pick_course(self):
        t = self.task
        if not t:
            return

        category = t.category

        def choose(raw):
            if t is not self.task or category != t.category or t.session.is_busy:
                return
            names = sorted(set((raw or "").splitlines()))
            if not names:
                QMessageBox.information(self, "读取课程", f"请先在自主选课页切换到「{category}」并查询，或直接勾选指定完整课名并输入。")
                return
            name, ok = QInputDialog.getItem(self, f"指定{category}", "当前页面已加载的课程（同名教学班均可）", names, 0, False)
            if ok and category == t.category and t is self.task and not t.session.is_busy:
                self.exact.setChecked(True)
                self.key.setText(name)
                self.edit()

        t.session.page.runJavaScript(r"""
            (() => {
              const active = [...document.querySelectorAll('#nav_tab .active a')]
                .some(a => /CATEGORY/.test(a.innerText.replace(/\s+/g,'')));
              if (!active) return '';
              return [...document.querySelectorAll('.kc_head h3 [id^="kcmc_"] a')]
                .filter(a => a.getClientRects().length)
                .map(a => a.innerText.trim().replace(/\s+/g,' ')).filter(Boolean).join('\n');
            })()
        """.replace("CATEGORY", "^主修课程$" if category == "主修课程" else "^通识选修课?$"), t.world, choose)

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
        self.edit()
        account = t.session
        identity = account.username
        mode = "自动确认选课弹窗" if t.auto else "弹窗由你确认，网页也可能直接提交"
        answer = QMessageBox.question(
            self, "启动选课助手？",
            f"账号　{account.nickname}（{identity}）\n{t.category} · {'全名匹配' if t.exact else '名称包含'}「{t.keyword}」\n"
            f"每轮间隔 {t.interval} 秒，{mode}。\n\n"
            f"将打开自主选课并真实点击选课，本次新增 {t.goal} 门后停止。切换账号后仍会运行。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (answer == QMessageBox.StandardButton.Yes and self.task is t
                and self.manager._active_session() is account and account.username == identity):
            if not t.start():
                self.refresh()
