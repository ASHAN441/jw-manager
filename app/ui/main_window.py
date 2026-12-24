"""教务系统管理器的主窗口（PySide6 + QtWebEngine，多账号独立会话）。"""

from __future__ import annotations

import csv
import io
import sqlite3
import html
import time
from pathlib import Path

from PySide6.QtCore import (
    QPoint,
    QRectF,
    QRegularExpression,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QKeySequence,
    QShortcut,
    QDesktopServices,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QInputDialog,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QStyle,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..meta import APP_NAME, APP_VERSION, DEVELOPER, EMAIL
from ..recognition import (
    MIN_PASSWORD_LENGTH,
    detect_account_info,
    is_valid_password,
    password_checks,
    valid_student_id,
)
from .course_dock import CourseDock
from .swap_dialog import SwapDialog
from ..security import EncryptionError
from ..session import (
    STATE_LOGGING,
    STATE_OFFLINE,
    STATE_ONLINE,
    AccountSession,
    account_initial,
)
from ..storage import AccountStore
from ..web import DEFAULT_LOGIN_URL, SYSTEM_URLS, external_login_url, timetable_url
from PySide6.QtWebEngineWidgets import QWebEngineView

MAX_SESSIONS = 10
DRAG_THRESHOLD = 4
GROUP_ROW_HEIGHT = 28
ACCOUNT_ROW_HEIGHT = 52
UNDO_LIMIT = 30
BATCH_LOGIN_STAGGER_MS = 150
BATCH_LOGIN_TIMEOUT_MS = 60_000
AUTO_SCROLL_EDGE = 14
AUTO_SCROLL_INTERVAL = 0.08
SELECTION_HINT_TEXT = "按住 Ctrl / Shift 或点左侧方框可多选"
HINT_TEXT = (
    "已登录会话会保留；关闭会话才清除 Cookie。"
    "拖动账号可在分组之间移动，拖动分组标题可调整分组顺序。"
)
HINT_STYLE = (
    "color:#6b7280;background:#f8fafc;border:1px solid #e6e8eb;"
    "border-radius:7px;padding:6px 7px;font-size:9.5px;line-height:1.45;"
)
HINT_LOCKED_TEXT = "搜索状态下不能拖动排序或跨组移动，清空搜索框后可继续调整。"
HINT_LOCKED_STYLE = (
    "color:#c2410c;background:#fff1e8;border:1px solid #f3c3a6;"
    "border-radius:7px;padding:6px 7px;font-size:9.5px;line-height:1.45;"
)


def close_all_prompt(count: int, busy: int) -> tuple[str, bool]:
    """返回「批量关闭会话」确认框的文案，以及是否按警告样式处理。

    批量关闭始终针对所有已打开的会话，与多选无关。
    """
    text = f"将关闭 {count} 个会话并清除 Cookie，账号会保留。"
    if busy:
        text += f"\n\n其中 {busy} 个正在运行任务，关闭会同时停止。"
    return text, busy > 0


class AccountDialog(QDialog):
    """用于新增或编辑账号的模态对话框，支持粘贴文字智能识别。"""

    _CHECK_IDLE = (
        "font-size:9px;padding:2px 6px;border-radius:9px;"
        "background:#f3f4f6;color:#9ca3af;"
    )
    _CHECK_OK = (
        "font-size:9px;padding:2px 6px;border-radius:9px;"
        "background:#dcfce7;color:#15803d;"
    )
    _CHECK_BAD = (
        "font-size:9px;padding:2px 6px;border-radius:9px;"
        "background:#fee2e2;color:#b91c1c;"
    )

    def __init__(
        self,
        parent,
        title: str,
        initial: dict | None = None,
        existing_usernames: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.result: dict | None = None

        initial = initial or {}
        self._initial_password = initial.get("password", "")
        self._existing_usernames = existing_usernames or {}

        self._nickname = QLineEdit(initial.get("nickname", ""))
        self._username = QLineEdit(initial.get("username", ""))
        self._username.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"\d{0,8}"), self)
        )
        self._password = QLineEdit(initial.get("password", ""))
        # 密码明文显示，方便添加/编辑时核对实际输入
        self._password.setEchoMode(QLineEdit.EchoMode.Normal)
        self._password.setMinimumWidth(260)
        self._password.setCursorPosition(0)
        self._notes = QLineEdit(initial.get("notes", ""))

        self._detect_timer = QTimer(self)
        self._detect_timer.setSingleShot(True)
        self._detect_timer.setInterval(250)
        self._detect_timer.timeout.connect(self._detect)

        self._smart_text = QPlainTextEdit()
        self._smart_text.setPlaceholderText(
            "例如：学号：20240004  密码：Abc@1234  姓名：张三"
        )
        self._smart_text.setFixedHeight(72)
        self._smart_text.textChanged.connect(self._schedule_detect)

        self._smart_preview = QLabel("粘贴后自动识别；蓝色=学号，黄色=密码，绿色=昵称")
        self._smart_preview.setTextFormat(Qt.TextFormat.RichText)
        self._smart_preview.setWordWrap(True)
        self._smart_preview.setMinimumHeight(44)
        self._smart_preview.setMaximumHeight(64)
        self._smart_preview.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._smart_preview.setStyleSheet(
            "background:#ffffff;border:1px dashed #d7dce3;border-radius:6px;"
            "padding:6px;font-size:10px;color:#6b7280;"
        )

        smart_box = QGroupBox("智能识别")
        smart_box.setStyleSheet(
            "QGroupBox { border:1px solid #e6e8eb; border-radius:8px; "
            "margin-top:8px; padding-top:8px; background:#f8fafc; "
            "font-size:10.5px; }"
            "QGroupBox::title { subcontrol-origin:margin; left:10px; "
            "padding:0 4px; color:#4b5563; }"
        )
        smart_layout = QVBoxLayout(smart_box)
        smart_layout.setContentsMargins(10, 8, 10, 9)
        smart_layout.setSpacing(5)

        smart_hint = QLabel(
            "粘贴一段账号信息，自动识别 8 位学号、密码和可选昵称。"
        )
        smart_hint.setStyleSheet("color:#6b7280;font-size:9.5px;")
        smart_layout.addWidget(smart_hint)
        smart_layout.addWidget(self._smart_text)

        smart_row = QHBoxLayout()
        smart_row.setSpacing(6)
        detect_button = QPushButton("识别")
        detect_button.setObjectName("primary")
        detect_button.setFixedHeight(26)
        detect_button.clicked.connect(self._detect)
        clear_button = QPushButton("清空")
        clear_button.setFixedHeight(26)
        clear_button.clicked.connect(self._clear_smart)
        smart_row.addWidget(detect_button)
        smart_row.addWidget(clear_button)
        smart_row.addStretch(1)
        smart_hint2 = QLabel("识别后可手动修改")
        smart_hint2.setStyleSheet("color:#9ca3af;font-size:9.5px;")
        smart_row.addWidget(smart_hint2)
        smart_layout.addLayout(smart_row)
        smart_layout.addWidget(self._smart_preview)

        self._id_hint = self._make_hint()
        self._pwd_hint = self._make_hint()
        self._nick_hint = self._make_hint()

        self._check_labels: dict[str, QLabel] = {}
        self._check_texts: dict[str, str] = {}
        checks_row = QHBoxLayout()
        checks_row.setContentsMargins(0, 0, 0, 0)
        checks_row.setSpacing(4)
        for key, text in (
            ("upper", "大写"),
            ("lower", "小写"),
            ("digit", "数字"),
            ("special", "特殊"),
            ("length", f"≥{MIN_PASSWORD_LENGTH}位"),
        ):
            label = QLabel(text)
            label.setStyleSheet(self._CHECK_IDLE)
            checks_row.addWidget(label)
            self._check_labels[key] = label
            self._check_texts[key] = text
        checks_row.addStretch(1)
        checks_widget = QWidget()
        checks_widget.setLayout(checks_row)

        id_block = self._field_block(self._username, self._id_hint)
        pwd_block = self._field_block(
            self._password, checks_widget, self._pwd_hint
        )
        nick_block = self._field_block(self._nickname, self._nick_hint)

        form = QFormLayout()
        form.setLabelAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        form.setFormAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.addRow("学号", id_block)
        form.addRow("密码", pwd_block)
        form.addRow("昵称（可选）", nick_block)
        form.addRow("备注（可选）", self._notes)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self._ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok_button.setText("保存")
        self._ok_button.setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addWidget(smart_box)
        layout.addLayout(form)
        layout.addWidget(buttons)

        self._username.textChanged.connect(self._validate)
        self._password.textChanged.connect(self._validate)
        self._nickname.textChanged.connect(self._validate)

        self.setMinimumWidth(560)
        self.resize(560, 630)
        self._validate()
        self._smart_text.setFocus()

    @staticmethod
    def _make_hint() -> QLabel:
        label = QLabel("")
        label.setWordWrap(True)
        label.setStyleSheet("font-size:9.5px;color:#6b7280;")
        return label

    @staticmethod
    def _field_block(*widgets: QWidget) -> QWidget:
        block = QWidget()
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        for widget in widgets:
            layout.addWidget(widget)
        return block

    @staticmethod
    def _set_hint(label: QLabel, text: str, kind: str = "muted") -> None:
        colors = {
            "muted": "#6b7280",
            "good": "#15803d",
            "bad": "#dc2626",
            "warn": "#b45309",
        }
        label.setText(text)
        label.setStyleSheet(f"font-size:9.5px;color:{colors.get(kind, colors['muted'])};")

    def _schedule_detect(self) -> None:
        self._detect_timer.start()

    def _detect(self) -> None:
        text = self._smart_text.toPlainText()
        if not text.strip():
            self._smart_preview.setText(
                "粘贴后自动识别；蓝色=学号，黄色=密码，绿色=昵称"
            )
            return
        info = detect_account_info(text)
        self._username.setText(info.student_id)
        self._password.setText(info.password)
        self._nickname.setText(info.nickname)
        self._render_preview(text, info)
        self._validate()

    def _render_preview(self, text: str, info) -> None:
        clipped = text[:400]
        ranges: list[dict] = []
        for value, start, kind in (
            (info.student_id, info.id_start, "id"),
            (info.password, info.password_start, "pwd"),
            (info.nickname, info.nickname_start, "name"),
        ):
            if value and 0 <= start < len(clipped):
                ranges.append(
                    {"start": start, "end": start + len(value), "kind": kind}
                )
        ranges.sort(key=lambda item: item["start"])
        styles = {
            "id": "background:#dbeafe;color:#1d4ed8;border-radius:3px;",
            "pwd": "background:#fef3c7;color:#92400e;border-radius:3px;",
            "name": "background:#dcfce7;color:#15803d;border-radius:3px;",
        }
        parts: list[str] = []
        last = 0
        for item in ranges:
            if item["start"] < last or item["end"] > len(clipped):
                continue
            segment = html.escape(clipped[last : item["start"]]).replace("\n", "<br>")
            marked = html.escape(
                clipped[item["start"] : item["end"]]
            ).replace("\n", "<br>")
            parts.append(segment)
            parts.append(
                f'<span style="{styles[item["kind"]]}">{marked}</span>'
            )
            last = item["end"]
        parts.append(html.escape(clipped[last:]).replace("\n", "<br>"))
        if len(text) > 400:
            parts.append("…")
        self._smart_preview.setText("".join(parts))

    def _clear_smart(self) -> None:
        self._detect_timer.stop()
        self._smart_text.blockSignals(True)
        self._smart_text.clear()
        self._smart_text.blockSignals(False)
        self._smart_preview.setText(
            "粘贴后自动识别；蓝色=学号，黄色=密码，绿色=昵称"
        )
        self._username.clear()
        self._password.clear()
        self._nickname.clear()
        self._notes.clear()
        self._validate()
        self._smart_text.setFocus()

    def _validate(self) -> None:
        username = self._username.text().strip()
        password = self._password.text()
        id_ok = valid_student_id(username)
        duplicate = username in self._existing_usernames
        checks = password_checks(password)
        pwd_ok = all(checks.values())
        unchanged = bool(self._initial_password) and password == self._initial_password
        acceptable = pwd_ok or unchanged
        self._ok_button.setEnabled(id_ok and acceptable)

        if not username:
            self._set_hint(self._id_hint, "需要填写 8 位纯数字学号")
        elif not id_ok:
            self._set_hint(self._id_hint, "学号必须是 8 位纯数字", "bad")
        elif duplicate:
            existing_name = self._existing_usernames.get(username) or ""
            if existing_name and existing_name != username:
                self._set_hint(
                    self._id_hint,
                    f"该学号已存在：{existing_name}（{username}）",
                    "bad",
                )
            else:
                self._set_hint(self._id_hint, "该学号已存在，请勿重复添加", "bad")
        else:
            self._set_hint(self._id_hint, "✓ 8 位学号", "good")

        for key, label in self._check_labels.items():
            base = self._check_texts[key]
            if not password:
                label.setText(base)
                label.setStyleSheet(self._CHECK_IDLE)
            elif checks[key]:
                label.setText("✓ " + base)
                label.setStyleSheet(self._CHECK_OK)
            else:
                label.setText("✗ " + base)
                label.setStyleSheet(self._CHECK_BAD)

        missing = []
        if not checks["upper"]:
            missing.append("大写")
        if not checks["lower"]:
            missing.append("小写")
        if not checks["digit"]:
            missing.append("数字")
        if not checks["special"]:
            missing.append("特殊")
        if not checks["length"]:
            missing.append(f"≥{MIN_PASSWORD_LENGTH}位")

        if not password:
            self._set_hint(
                self._pwd_hint,
                f"至少 {MIN_PASSWORD_LENGTH} 位，包含大写、小写、数字和特殊字符（英文符号或全角！）",
            )
        elif pwd_ok:
            self._set_hint(self._pwd_hint, "✓ 密码符合要求", "good")
        elif unchanged:
            self._set_hint(
                self._pwd_hint, "原密码未修改，仍按原密码保存", "warn"
            )
        else:
            self._set_hint(
                self._pwd_hint, "缺少：" + "、".join(missing), "bad"
            )

        nickname = self._nickname.text().strip()
        if nickname:
            self._set_hint(self._nick_hint, f"昵称：{nickname}")
        elif id_ok:
            self._set_hint(
                self._nick_hint,
                f"未填写昵称，保存时将使用学号 {username} 作为昵称",
            )
        else:
            self._set_hint(
                self._nick_hint, "未填写昵称时，保存将使用学号作为昵称"
            )

        if not id_ok:
            self._ok_button.setToolTip("请先填写 8 位纯数字学号")
        elif not acceptable:
            self._ok_button.setToolTip(
                f"密码至少 {MIN_PASSWORD_LENGTH} 位，并包含大写、小写、数字和特殊字符（英文符号或全角！）"
            )
        elif duplicate:
            self._ok_button.setToolTip("该学号已存在，保存时会再次确认")
        else:
            self._ok_button.setToolTip("")

    def _accept(self) -> None:
        username = self._username.text().strip()
        password = self._password.text()
        if not valid_student_id(username):
            QMessageBox.warning(self, "提示", "学号必须是 8 位纯数字")
            return
        unchanged = bool(self._initial_password) and password == self._initial_password
        if not is_valid_password(password) and not unchanged:
            QMessageBox.warning(
                self,
                "提示",
                f"密码至少 {MIN_PASSWORD_LENGTH} 位，并同时包含大写字母、"
                "小写字母、数字和特殊字符（英文符号或全角！）",
            )
            return
        if username in self._existing_usernames:
            existing_name = self._existing_usernames.get(username) or ""
            label = (
                existing_name
                if existing_name and existing_name != username
                else "已有账号"
            )
            answer = QMessageBox.question(
                self,
                "学号重复",
                f"学号 {username} 之前已经添加过（昵称：{label}）。\n"
                "仍要添加一个重复账号吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        nickname = self._nickname.text().strip() or username
        self.result = {
            "nickname": nickname,
            "username": username,
            "password": password,
            "notes": self._notes.text().strip(),
        }
        self.accept()


class _SelectionBox(QWidget):
    """行首的勾选框：悬停或已选中时出现，勾选状态自己画，避免字体缺字。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(15, 15)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._checked = False

    def set_checked(self, checked: bool) -> None:
        if self._checked == checked:
            return
        self._checked = checked
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self._checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#087c70"))
            painter.drawRoundedRect(rect, 4, 4)
            pen = QPen(QColor("#ffffff"), 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            path = QPainterPath()
            path.moveTo(3.6, 7.6)
            path.lineTo(6.4, 10.4)
            path.lineTo(11.2, 4.8)
            painter.drawPath(path)
        else:
            painter.setPen(QPen(QColor("#cfd6df"), 1))
            painter.setBrush(QColor("#ffffff"))
            painter.drawRoundedRect(rect, 4, 4)


class AccountRow(QWidget):
    """账号列表中的一行：头像、昵称、用户名、会话状态。"""

    def __init__(self, nickname: str, username: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("accountRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(50)

        self._active = None
        self._selected = False
        self._hovered = False
        self._avatar_text = account_initial(nickname)

        self._sel_box = _SelectionBox()
        policy = self._sel_box.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._sel_box.setSizePolicy(policy)
        self._sel_box.setVisible(False)

        self._avatar = QLabel(self._avatar_text)
        self._avatar.setFixedSize(30, 30)
        self._avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._name = QLabel(nickname)
        self._name.setStyleSheet("font-size:13px;font-weight:600;color:#1f2329;")
        self._name.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._user = QLabel(username)
        self._user.setStyleSheet("font-size:12px;color:#475569;")
        self._user.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )

        meta = QVBoxLayout()
        meta.setContentsMargins(0, 0, 0, 0)
        meta.setSpacing(1)
        meta.addWidget(self._name)
        meta.addWidget(self._user)

        self._status = QLabel("未登录")
        # 固定高度，避免被行高拉成一整块灰底
        self._status.setFixedHeight(18)
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 5, 7, 5)
        layout.setSpacing(7)
        layout.addWidget(self._sel_box, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._avatar)
        layout.addLayout(meta, 1)
        layout.addWidget(self._status)

        self.set_active(False)
        self.set_status("未登录", "offline")

    def set_selected(self, selected: bool) -> None:
        if self._selected == selected:
            return
        self._selected = selected
        self._sel_box.set_checked(selected)
        self._refresh_box()

    def set_hovered(self, hovered: bool) -> None:
        self._hovered = hovered
        self._refresh_box()

    def _refresh_box(self) -> None:
        # 悬停或已选中才露出勾选框，平时保持列表干净
        self._sel_box.setVisible(bool(self._selected or self._hovered))

    def set_identity(self, nickname: str, username: str) -> None:
        self._name.setText(nickname)
        self._user.setText(username)
        self._avatar_text = account_initial(nickname)
        self._avatar.setText(self._avatar_text)

    def set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        if active:
            self.setStyleSheet(
                "QWidget#accountRow { background:#e5f6f2; border:1px solid #b5e6de; "
                "border-radius:8px; }"
            )
            self._avatar.setStyleSheet(
                "background:#087c70;color:#ffffff;border-radius:15px;"
                "font-size:10px;font-weight:600;"
            )
        else:
            self.setStyleSheet(
                "QWidget#accountRow { background:transparent; border:1px solid transparent; "
                "border-radius:8px; }"
            )
            self._avatar.setStyleSheet(
                "background:#e0ebff;color:#1d4ed8;border-radius:15px;"
                "font-size:10px;font-weight:600;"
            )

    def set_status(self, text: str, kind: str) -> None:
        colors = {
            "online": ("#15803d", "#e9f7ef"),
            "offline": ("#6b7280", "#f3f4f6"),
            "logging": ("#1d4ed8", "#e0ebff"),
            "running": ("#c2410c", "#fff1e8"),
        }
        fg, bg = colors.get(kind, colors["offline"])
        self._status.setText(text)
        self._status.setStyleSheet(
            f"color:{fg};background:{bg};border-radius:9px;padding:2px 7px;"
            "font-size:9.5px;"
        )


class DragGhost(QFrame):
    """拖动时跟随鼠标的半透明行影，带阴影，不接收鼠标事件。"""

    def __init__(self, source: QWidget, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setObjectName("dragGhost")
        self.setStyleSheet("#dragGhost { background: transparent; }")

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(15, 23, 42, 70))
        self.setGraphicsEffect(shadow)

        pixmap = source.grab()
        ratio = pixmap.devicePixelRatio() or 1.0
        size = QSize(round(pixmap.width() / ratio), round(pixmap.height() / ratio))
        translucent = QPixmap(pixmap.size())
        translucent.setDevicePixelRatio(ratio)
        translucent.fill(Qt.GlobalColor.transparent)
        painter = QPainter(translucent)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # 圆角裁切 + 描边，让浮起行像一张抬起来的卡片
        path = QPainterPath()
        path.addRoundedRect(QRectF(1, 1, size.width() - 2, size.height() - 2), 9, 9)
        painter.setClipPath(path)
        # 先铺一层不透明白底：非激活行本身是透明背景，否则浮起时会只剩文字
        painter.fillPath(path, QColor("#ffffff"))
        painter.setOpacity(0.97)
        painter.drawPixmap(0, 0, pixmap)
        painter.setClipping(False)
        painter.setPen(QPen(QColor("#b9d0f8"), 1))
        painter.drawPath(path)
        painter.end()

        self._label = QLabel(self)
        self._label.setPixmap(translucent)
        self._label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.resize(size)
        self._label.resize(size)
        self.move(0, 0)
        self.show()


class GroupHeaderWidget(QWidget):
    """分组标题：折叠箭头、文件夹图标、名称、账号数、在线数、⋯ 菜单。"""

    menu_requested = Signal(object)  # 分组 id；未分组传 None

    def __init__(
        self,
        group_id: int | None,
        name: str,
        count: int,
        online: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.group_id = group_id
        self.setObjectName("groupHead")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "QWidget#groupHead { background: transparent; border-radius: 6px; }"
            "QWidget#groupHead:hover { background: #f4f6fa; }"
        )
        self.setFixedHeight(GROUP_ROW_HEIGHT)
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 4, 0)
        layout.setSpacing(5)

        self._chevron = QLabel("−")
        self._chevron.setFixedWidth(10)
        self._chevron.setStyleSheet("color:#8b96a6;font-size:9px;")
        layout.addWidget(self._chevron)

        self._icon = QLabel()
        self._icon.setPixmap(_folder_pixmap(ungrouped=group_id is None))
        self._icon.setFixedSize(14, 14)
        layout.addWidget(self._icon)

        self._name = QLabel(name)
        self._name.setStyleSheet(
            "color:#1f2329;font-size:11.5px;font-weight:600;"
            if group_id is not None
            else "color:#5b6472;font-size:11.5px;font-weight:500;"
        )
        layout.addWidget(self._name, 0)

        self._count = QLabel(str(count))
        self._count.setStyleSheet(
            "color:#6b7280;background:#f3f4f6;border-radius:8px;"
            "padding:1px 5px;font-size:9px;"
        )
        layout.addWidget(self._count)

        layout.addStretch(1)

        self._online = QLabel(f"{online} 已登录" if online else "")
        self._online.setStyleSheet("color:#15803d;font-size:9px;")
        layout.addWidget(self._online)

        if group_id is not None:
            menu = QToolButton(self)
            menu.setText("···")
            menu.setCursor(Qt.CursorShape.PointingHandCursor)
            menu.setToolTip("分组操作")
            menu.setStyleSheet(
                "QToolButton{border:none;background:transparent;color:#9ca3af;"
                "font-size:11px;padding:0 3px;}"
                "QToolButton:hover{background:#e9edf3;color:#1f2329;border-radius:4px;}"
            )
            menu.clicked.connect(lambda: self.menu_requested.emit(self.group_id))
            layout.addWidget(menu)

    def set_collapsed(self, collapsed: bool) -> None:
        self._chevron.setText("+" if collapsed else "−")

    def set_counts(self, count: int, online: int) -> None:
        self._count.setText(str(count))
        self._online.setText(f"{online} 已登录" if online else "")

    def set_name(self, name: str) -> None:
        self._name.setText(name)


def _folder_pixmap(ungrouped: bool = False) -> QPixmap:
    """画一个小文件夹图标（不走 emoji，避免字体缺字）。"""
    ratio = 2.0
    size = 14
    pixmap = QPixmap(int(size * ratio), int(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor("#9aa4b2") if ungrouped else QColor("#d8a13a")
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    body = QPainterPath()
    body.addRoundedRect(QRectF(1.2, 4.4, 11.6, 8.2), 1.8, 1.8)
    painter.drawPath(body)
    tab = QPainterPath()
    tab.addRoundedRect(QRectF(1.6, 2.2, 5.6, 4.0), 1.4, 1.4)
    painter.drawPath(tab)
    painter.end()
    return pixmap


class AccountTree(QTreeWidget):
    """分组树：分组标题 + 组内账号，支持多选、拖动账号跨组、拖动分组换序。"""

    accounts_dropped = Signal(list, object, int)  # 账号 id 列表、目标分组 id（None=未分组）、组内插入位
    group_dropped = Signal(list)  # 新分组顺序
    account_activated = Signal(int)  # 单击某行 = 切换账号
    selection_changed = Signal(list)  # 当前选中账号 id（按显示顺序）

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setDragEnabled(False)
        self.setExpandsOnDoubleClick(False)
        self.setStyleSheet(
            "QTreeWidget#accountTree { border:1px solid #e6e8eb; border-radius:8px;"
            " background:#ffffff; }"
            "QTreeWidget#accountTree::item { padding:0px; margin:0px; border:none; }"
            "QTreeWidget#accountTree::item:selected { background:transparent; }"
            "QTreeWidget#accountTree QScrollBar:vertical { width:8px; background:transparent;"
            " margin:2px; }"
            "QTreeWidget#accountTree QScrollBar::handle:vertical { background:#dfe3e8;"
            " border-radius:3px; min-height:24px; }"
            "QTreeWidget#accountTree QScrollBar::add-line,"
            " QTreeWidget#accountTree QScrollBar::sub-line { height:0px; }"
        )
        self.setObjectName("accountTree")

        self._drag_enabled = True
        self._press_item: QTreeWidgetItem | None = None
        self._press_y = 0.0
        self._press_box = False
        self._grab_offset = 0.0
        self._drag: dict | None = None
        self._line: QFrame | None = None
        self._last_scroll = 0.0
        self._selected: set[int] = set()
        self._anchor: int | None = None
        self._hover_item: QTreeWidgetItem | None = None

        self.itemExpanded.connect(self._sync_chevron)
        self.itemCollapsed.connect(self._sync_chevron)

    # ---------------------------------------------------------------- 结构
    @staticmethod
    def is_group_item(item: QTreeWidgetItem | None) -> bool:
        return item is not None and item.parent() is None

    def group_id_of(self, item: QTreeWidgetItem) -> int | None:
        value = item.data(0, Qt.ItemDataRole.UserRole)
        return None if value in (None, -1) else int(value)

    def group_items(self) -> list[QTreeWidgetItem]:
        return [self.topLevelItem(index) for index in range(self.topLevelItemCount())]

    def account_items(self) -> list[QTreeWidgetItem]:
        items: list[QTreeWidgetItem] = []
        for group in self.group_items():
            items.extend(group.child(index) for index in range(group.childCount()))
        return items

    def item_for_account(self, account_id: int) -> QTreeWidgetItem | None:
        for item in self.account_items():
            if int(item.data(0, Qt.ItemDataRole.UserRole)) == account_id:
                return item
        return None

    def ordered_account_ids(self) -> list[int]:
        return [
            int(item.data(0, Qt.ItemDataRole.UserRole))
            for item in self.account_items()
        ]

    def set_drag_enabled(self, enabled: bool) -> None:
        self._drag_enabled = bool(enabled)
        if not self._drag_enabled:
            self._finish_drag()

    def _sync_chevron(self, item: QTreeWidgetItem) -> None:
        widget = self.itemWidget(item, 0)
        if isinstance(widget, GroupHeaderWidget):
            widget.set_collapsed(not item.isExpanded())

    # ---------------------------------------------------------------- 选择
    def selected_ids(self) -> list[int]:
        return [aid for aid in self.ordered_account_ids() if aid in self._selected]

    def is_selected(self, account_id: int) -> bool:
        return account_id in self._selected

    def clear_selection(self) -> None:
        if not self._selected:
            return
        self._selected.clear()
        self._anchor = None
        self._refresh_rows()
        self.selection_changed.emit([])

    def set_selection(self, ids: list[int], emit: bool = False) -> None:
        existing = {int(item.data(0, Qt.ItemDataRole.UserRole)) for item in self.account_items()}
        self._selected = {aid for aid in ids if aid in existing}
        self._refresh_rows()
        if emit:
            self.selection_changed.emit(self.selected_ids())

    def select_only(self, account_id: int) -> None:
        if self._selected == {account_id}:
            self._anchor = account_id
            return
        self._selected = {account_id}
        self._anchor = account_id
        self._refresh_rows()
        self.selection_changed.emit(self.selected_ids())

    def toggle_account(self, account_id: int) -> None:
        if account_id in self._selected:
            self._selected.discard(account_id)
        else:
            self._selected.add(account_id)
        self._anchor = account_id
        self._refresh_rows()
        self.selection_changed.emit(self.selected_ids())

    def select_range(self, to_id: int) -> None:
        order = self.ordered_account_ids()
        if self._anchor not in order or to_id not in order:
            self.select_only(to_id)
            return
        start = order.index(self._anchor)
        end = order.index(to_id)
        if start > end:
            start, end = end, start
        self._selected = set(order[start : end + 1])
        self._refresh_rows()
        self.selection_changed.emit(self.selected_ids())

    def select_all(self) -> None:
        self._selected = set(self.ordered_account_ids())
        self._refresh_rows()
        self.selection_changed.emit(self.selected_ids())

    def select_group(self, group_id: int | None) -> None:
        target = self._find_group_item(group_id)
        if target is None:
            return
        ids = {
            int(target.child(i).data(0, Qt.ItemDataRole.UserRole))
            for i in range(target.childCount())
        }
        self._selected = ids
        self._refresh_rows()
        self.selection_changed.emit(self.selected_ids())

    def _refresh_rows(self) -> None:
        for item in self.account_items():
            widget = self.itemWidget(item, 0)
            if isinstance(widget, AccountRow):
                account_id = int(item.data(0, Qt.ItemDataRole.UserRole))
                widget.set_selected(account_id in self._selected)

    # ---------------------------------------------------------------- 鼠标
    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        item = self.itemAt(pos.toPoint())
        super().mousePressEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or item is None:
            self._press_item = None
            self._press_box = False
            return
        self._press_item = item
        self._press_y = pos.y()
        self._press_box = False
        rect = self.visualItemRect(item)
        self._grab_offset = pos.y() - rect.top()
        if not self.is_group_item(item) and pos.x() <= rect.left() + 26:
            self._press_box = True

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is None:
            self._update_hover(self.itemAt(event.position().toPoint()))
        if (
            not self._drag_enabled
            or self._press_item is None
            or self._press_box
            or not event.buttons() & Qt.MouseButton.LeftButton
        ):
            super().mouseMoveEvent(event)
            return
        if self._drag is None:
            if abs(event.position().y() - self._press_y) < DRAG_THRESHOLD:
                return
            self._start_drag()
            if self._drag is None:
                return
        self._auto_scroll(event.position().y())
        self._move_drag(event.position().y())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        item = self._press_item
        press_box = self._press_box
        if self._drag is not None:
            drag = self._drag
            result = self._drop_target(event.position().y())
            outside = not self.viewport().rect().contains(event.position().toPoint())
            order: list[int] | None = None
            if not outside and result is not None and drag["kind"] == "group":
                index = result[0] if isinstance(result, tuple) else int(result)
                order = self._ordered_group_ids(index)
            self._finish_drag()
            self._press_item = None
            self._press_box = False
            event.accept()
            if outside or result is None:
                return
            if drag["kind"] == "account":
                group_id, index = result
                self.accounts_dropped.emit(drag["ids"], group_id, index)
            elif order:
                self.group_dropped.emit(order)
            return

        self._press_item = None
        self._press_box = False
        super().mouseReleaseEvent(event)
        if item is None:
            return
        if self.is_group_item(item):
            # 单击分组标题 = 折叠/展开
            item.setExpanded(not item.isExpanded())
            return
        account_id = int(item.data(0, Qt.ItemDataRole.UserRole))
        if press_box:
            self.toggle_account(account_id)
            return
        modifiers = event.modifiers()
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            self.toggle_account(account_id)
        elif modifiers & Qt.KeyboardModifier.ShiftModifier:
            self.select_range(account_id)
        else:
            self.select_only(account_id)
            self.account_activated.emit(account_id)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        item = self.itemAt(event.position().toPoint())
        if self.is_group_item(item):
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._update_hover(None)
        super().leaveEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self._drag is not None:
            self._finish_drag()
            self._press_item = None
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self._selected:
            self.clear_selection()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_A
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.select_all()
            event.accept()
            return
        super().keyPressEvent(event)

    def _update_hover(self, item: QTreeWidgetItem | None) -> None:
        if item is self._hover_item:
            return
        if self._hover_item is not None:
            widget = self.itemWidget(self._hover_item, 0)
            if isinstance(widget, AccountRow):
                widget.set_hovered(False)
        self._hover_item = item if item is not None and not self.is_group_item(item) else None
        if self._hover_item is not None:
            widget = self.itemWidget(self._hover_item, 0)
            if isinstance(widget, AccountRow):
                widget.set_hovered(True)

    # ---------------------------------------------------------------- 拖动
    def _start_drag(self) -> None:
        item = self._press_item
        if item is None:
            return
        widget = self.itemWidget(item, 0)
        if widget is None:
            return
        if self.is_group_item(item):
            group_id = self.group_id_of(item)
            if group_id is None:
                return  # 未分组固定最后，不参与排序
            self._drag = {"kind": "group", "item": item, "id": group_id}
            opacity = 0.55
        else:
            account_id = int(item.data(0, Qt.ItemDataRole.UserRole))
            ids = (
                self.selected_ids()
                if account_id in self._selected and len(self._selected) > 1
                else [account_id]
            )
            self._drag = {"kind": "account", "item": item, "id": account_id, "ids": ids}
            opacity = 0.4
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        # 先抓图再调暗，否则浮起卡片会连带被调暗成半透明
        self._drag["ghost"] = DragGhost(widget, self.viewport())
        self._dim_item(item, opacity)
        if self._drag["kind"] == "account" and len(self._drag["ids"]) > 1:
            badge = QLabel(f"共 {len(self._drag['ids'])} 个", self._drag["ghost"])
            badge.setStyleSheet(
                "background:#087c70;color:#ffffff;border-radius:8px;"
                "padding:1px 6px;font-size:9px;"
            )
            badge.adjustSize()
            ghost = self._drag["ghost"]
            badge.move(ghost.width() - badge.width() - 6, (ghost.height() - badge.height()) // 2)
            badge.show()
            self._drag["badge"] = badge
        self._line = QFrame(self.viewport())
        self._line.setObjectName("dropLine")
        self._line.setStyleSheet(
            "QFrame#dropLine { background:#087c70; border-radius:1px; }"
        )
        self._line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._line.resize(max(40, self.viewport().width() - 10), 2)
        self._line.show()

    def _dim_item(self, item: QTreeWidgetItem, opacity: float) -> None:
        widget = self.itemWidget(item, 0)
        if widget is None:
            return
        effect = QGraphicsOpacityEffect(self)
        effect.setOpacity(opacity)
        widget.setGraphicsEffect(effect)
        self._drag["dimmed"] = (widget, effect)

    def _drop_target(self, y: float) -> tuple[object, int] | None:
        drag = self._drag
        if drag is None:
            return None
        if drag["kind"] == "group":
            return (self._group_insert_index(y), 0)
        return self._account_target(y)

    def _account_target(self, y: float) -> tuple[object, int] | None:
        drag = self._drag
        assert drag is not None
        item = self.itemAt(QPoint(20, int(y)))
        if item is None:
            groups = self.group_items()
            item = groups[-1] if groups else None
        if item is None:
            return None
        group_item = item if self.is_group_item(item) else item.parent()
        if group_item is None:
            return None
        group_id = self.group_id_of(group_item)
        moving = set(drag.get("ids", []))
        target_index = 0
        for index in range(group_item.childCount()):
            child = group_item.child(index)
            child_id = int(child.data(0, Qt.ItemDataRole.UserRole))
            if child_id in moving:
                continue
            rect = self.visualItemRect(child)
            if y < rect.center().y():
                return (group_id, target_index)
            target_index += 1
        return (group_id, target_index)

    def _group_insert_index(self, y: float) -> int:
        drag = self._drag
        assert drag is not None
        index = 0
        for group in self.group_items():
            if group is drag["item"]:
                continue
            if y < self.visualItemRect(group).center().y():
                return index
            index += 1
        return index

    def _move_drag(self, y: float) -> None:
        drag = self._drag
        if drag is None:
            return
        ghost: DragGhost = drag["ghost"]
        top = max(0, min(y - self._grab_offset, self.viewport().height() - 12))
        ghost.move(0, int(top))

        if drag["kind"] == "account":
            target = self._account_target(y)
            if target is None:
                self._line.hide()
                return
            group_id, index = target
            group_item = self._find_group_item(group_id)
            if group_item is None:
                self._line.hide()
                return
            moving = set(drag.get("ids", []))
            rows = [
                group_item.child(i)
                for i in range(group_item.childCount())
                if int(group_item.child(i).data(0, Qt.ItemDataRole.UserRole)) not in moving
            ]
            if index >= len(rows):
                rect = self.visualItemRect(rows[-1] if rows else group_item)
                line_y = rect.bottom() + 1
            else:
                line_y = self.visualItemRect(rows[index]).top() - 1
            self._line.move(5, int(max(0, line_y)))
            self._line.show()
            self._line.raise_()
        else:
            index = self._group_insert_index(y)
            groups = [g for g in self.group_items() if g is not drag["item"]]
            if index >= len(groups):
                rect = self.visualItemRect(groups[-1])
                line_y = rect.bottom() + 1
            else:
                line_y = self.visualItemRect(groups[index]).top() - 1
            self._line.move(5, int(max(0, line_y)))
            self._line.show()
            self._line.raise_()

    def _find_group_item(self, group_id: object) -> QTreeWidgetItem | None:
        for group in self.group_items():
            if self.group_id_of(group) == group_id:
                return group
        return None

    def _ordered_group_ids(self, index: int) -> list[int]:
        drag = self._drag
        assert drag is not None
        ids = [
            self.group_id_of(group)
            for group in self.group_items()
            if group is not drag["item"] and self.group_id_of(group) is not None
        ]
        ids.insert(index, self.group_id_of(drag["item"]))
        return ids

    def _auto_scroll(self, y: float) -> None:
        bar = self.verticalScrollBar()
        if bar.maximum() <= bar.minimum():
            return
        now = time.monotonic()
        if now - self._last_scroll < AUTO_SCROLL_INTERVAL:
            return
        if y < AUTO_SCROLL_EDGE:
            bar.setValue(bar.value() - 1)
        elif y > self.viewport().height() - AUTO_SCROLL_EDGE:
            bar.setValue(bar.value() + 1)
        else:
            return
        self._last_scroll = now

    def _finish_drag(self) -> None:
        drag = self._drag
        line = getattr(self, "_line", None)
        if line is not None:
            line.deleteLater()
            self._line = None
        if drag is None:
            self.unsetCursor()
            return
        ghost = drag.get("ghost")
        if ghost is not None:
            ghost.deleteLater()
        dimmed = drag.get("dimmed")
        if dimmed is not None:
            widget, _effect = dimmed
            widget.setGraphicsEffect(None)
        self._drag = None
        self.unsetCursor()


class MainWindow(QMainWindow):
    def __init__(self, store: AccountStore) -> None:
        super().__init__()
        self._store = store
        self._sessions: dict[int, AccountSession] = {}
        self._rows: dict[int, AccountRow] = {}
        self._group_headers = {}
        self._active_account_id: int | None = None
        self._batch_login_queue: list[int] = []
        self._batch_login_active = False
        self._batch_login_current_id: int | None = None
        self._batch_login_results: list[tuple[str, bool, str]] = []
        self._batch_login_pending: set[int] = set()
        self._batch_login_timeout = QTimer(self)
        self._batch_login_timeout.setSingleShot(True)
        self._batch_login_timeout.timeout.connect(self._finish_batch_login)
        self._batch_eval_active = False
        self._task_detail_labels: dict[int, QLabel] = {}
        self._group_expanded: dict[object, bool] = {}
        self._undo_stack: list[dict] = []

        self._clipboard_timer = QTimer(self)
        self._clipboard_timer.setSingleShot(True)
        self._clipboard_timer.timeout.connect(self._clear_clipboard)
        self._copied_text = None
        QApplication.clipboard().dataChanged.connect(self._forget_copy)

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        screen = self.screen().availableGeometry()
        self.resize(min(1440, screen.width()), min(860, max(560, screen.height()-50)))
        self._build_ui()
        self._build_toast()
        self._refresh_accounts()

        undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        undo.setContext(Qt.ShortcutContext.WindowShortcut)
        undo.activated.connect(self._undo)

        active_id = self._store.get_active_account_id()
        accounts = self._store.list_accounts()
        if active_id is None and accounts:
            active_id = int(accounts[0]["id"])
        if active_id is not None:
            self._activate_account(active_id, create=True)
        else:
            self._show_welcome()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(splitter)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(2)
        top = QFrame(objectName="workTop")
        strip = QHBoxLayout(top)
        strip.setContentsMargins(19, 9, 18, 9)
        brand = QLabel("教务工作台", objectName="brand")
        strip.addWidget(brand)
        strip.addSpacing(12)
        strip.addWidget(QLabel(f"多账号管理　/　v{APP_VERSION}"))
        strip.addStretch()
        self.setMenuWidget(top)

        sidebar_content = QWidget()
        side = QVBoxLayout(sidebar_content)
        side.setContentsMargins(10, 9, 10, 9)
        sidebar_content.setObjectName("accountPanel")
        side.setSpacing(8)
        account_head = QHBoxLayout()
        account_head.addWidget(QLabel("账号", objectName="accountTitle"))
        account_head.addStretch()
        manage = QPushButton("管理")
        menu = QMenu(manage)
        manage.setMenu(menu)
        account_head.addWidget(manage)
        side.addLayout(account_head)

        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self._search = QLineEdit()
        self._search.setPlaceholderText("搜索姓名、学号或分组")
        self._search.setFixedHeight(28)
        self._search.setClearButtonEnabled(True)
        self._search_timer = QTimer(self, singleShot=True, interval=130)
        self._search_timer.timeout.connect(self._refresh_accounts)
        self._search.textChanged.connect(self._filter_changed)
        self._search.returnPressed.connect(self._refresh_accounts)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._search.setFocus)
        search_row.addWidget(self._search, 1)

        self._new_group_button = QPushButton("＋ 分组")
        self._new_group_button.setFixedHeight(28)
        self._new_group_button.setToolTip("新建一个账号分组")
        self._new_group_button.setStyleSheet(
            "QPushButton{font-size:10.5px;padding:0 8px;}"
        )
        self._new_group_button.clicked.connect(self._create_group)
        search_row.addWidget(self._new_group_button)
        side.addLayout(search_row)

        self._session_count = QLabel(f"已开会话 0 / {MAX_SESSIONS} · 独立 Cookie")
        self._session_count.setStyleSheet("color:#cae4ea;font-size:12px;")
        self._login_all_button = QPushButton("全部登录")
        self._login_all_button.setObjectName("linkButton")
        self._login_all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._login_all_button.clicked.connect(self._login_all)
        strip.addWidget(self._session_count)

        self._selection_bar = QHBoxLayout()
        self._selection_bar.setSpacing(6)
        self._selection_label = QLabel(SELECTION_HINT_TEXT)
        self._selection_label.setStyleSheet("color:#6b7280;font-size:9.5px;")
        self._selection_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._selection_bar.addWidget(self._selection_label, 1)

        self._clear_selection_button = QPushButton("清除")
        self._clear_selection_button.setFixedHeight(22)
        self._clear_selection_button.setStyleSheet(
            "QPushButton{font-size:10px;padding:0 7px;}"
        )
        self._clear_selection_button.setEnabled(False)
        self._clear_selection_button.clicked.connect(self._clear_selection)
        self._selection_bar.addWidget(self._clear_selection_button)

        self._move_group_button = QToolButton()
        self._move_group_button.setText("移到分组")
        self._move_group_button.setFixedHeight(22)
        self._move_group_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._move_group_button.setStyleSheet(
            "QToolButton{font-size:10px;padding:0 7px;border:1px solid #cfe0fb;"
            "border-radius:6px;background:#f2f7ff;color:#1d4ed8;font-weight:600;}"
            "QToolButton:hover{background:#e6f0ff;}"
            "QToolButton:disabled{color:#9ca3af;border-color:#e6e8eb;background:#f7f8fa;}"
        )
        self._move_group_button.setMenu(QMenu(self._move_group_button))
        self._move_group_button.setEnabled(False)
        self._selection_bar.addWidget(self._move_group_button)
        side.addLayout(self._selection_bar)

        self._account_list = AccountTree()
        # 多选工具条占了 22px，列表相应收一点，保证「关于」仍在首屏
        self._account_list.setMinimumHeight(155)
        self._account_list.account_activated.connect(self._on_account_activated)
        self._account_list.accounts_dropped.connect(self._on_accounts_dropped)
        self._account_list.group_dropped.connect(self._on_group_dropped)
        self._account_list.selection_changed.connect(self._on_selection_changed)
        self._account_list.itemExpanded.connect(self._remember_expansion)
        self._account_list.itemCollapsed.connect(self._remember_expansion)
        self._account_list.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self._account_list.customContextMenuRequested.connect(
            self._show_account_menu
        )
        side.addWidget(self._account_list, 1)

        self._hint_label = QLabel(HINT_TEXT)
        self._hint_label.setWordWrap(True)
        self._hint_label.setStyleSheet(HINT_STYLE)
        side.addWidget(self._hint_label)

        self._login_button = QPushButton("打开并登录")
        self._login_button.setObjectName("primary")
        self._login_button.setFixedHeight(28)
        self._login_button.clicked.connect(self._open_and_login)

        self._browser_button = QPushButton("浏览器登录")
        self._browser_button.setFixedHeight(28)
        self._browser_button.setToolTip("在系统默认浏览器中打开教务系统登录页")
        self._browser_button.clicked.connect(self._open_in_default_browser)
        actions = [
            ("复制用户名", self._copy_username),
            ("复制密码", self._copy_password),
            ("添加", self._add_account),
            ("编辑", self._edit_account),
            ("删除", self._delete_account),
            ("导入 CSV", self._import_csv),
            ("导出 CSV", self._export_csv),
        ]
        self._action_buttons: dict[str, QPushButton] = {}
        for text, handler in actions:
            button = QPushButton(text)
            button.setFixedHeight(26)
            button.setStyleSheet("font-size:10.5px;padding:2px 4px;")
            button.clicked.connect(handler)
            if text == "添加":
                button.setText("＋ 添加账号")
                button.setObjectName("primary")
                button.setFixedHeight(33)
                account_head.addWidget(button)
            elif text != "编辑":
                button.setParent(self)
                button.hide()
                action = menu.addAction(text)
                action.triggered.connect(button.click)
                menu.aboutToShow.connect(lambda b=button, item=action: item.setEnabled(b.isEnabled()))
            self._action_buttons[text] = button

        self._export_button = QPushButton("导出课表")
        self._export_button.setObjectName("export")
        self._export_button.setFixedHeight(28)
        self._export_button.setToolTip("导出当前账号的学生课表 PDF")
        self._export_button.clicked.connect(self._open_timetable)

        self._course_button = QPushButton("循环选课")
        self._course_button.clicked.connect(self._show_course)

        self._swap_button = QPushButton("双账号换课")

        self._swap_button.clicked.connect(self._show_swap)

        self._swap_dialog = None

        self._eval_button = QPushButton("评教")
        self._eval_button.setObjectName("eval")
        self._eval_button.setFixedHeight(28)
        self._eval_button.setToolTip("打开当前账号的学生评教并注入评教助手")
        self._eval_button.clicked.connect(self._open_evaluation)

        self._batch_eval_button = QPushButton("批量评教（已登录账号）")
        self._batch_eval_button.setObjectName("eval")
        self._batch_eval_button.setFixedHeight(28)
        self._batch_eval_button.setStyleSheet(
            "QPushButton { background:#fff1e8; color:#c2410c; border:1px solid #f3c3a6;"
            "font-size:11px; font-weight:600; }"
            "QPushButton:hover { background:#ffe8d9; }"
            "QPushButton:disabled { color:#9ca3af; border:1px solid #d1d5db;"
            "background:#eef0f3; }"
        )
        self._batch_eval_button.clicked.connect(self._batch_evaluate)
        side.addWidget(self._login_all_button)
        self._login_all_button.setObjectName("batchLogin")
        self._login_all_button.setFixedHeight(32)
        side.addWidget(self._batch_eval_button)

        self._close_all_button = QPushButton("批量关闭会话")
        self._close_all_button.setObjectName("danger")
        self._close_all_button.setFixedHeight(28)
        self._close_all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_all_button.setToolTip("一次关闭所有已打开的会话并清除 Cookie，账号与密码保留")
        self._close_all_button.setEnabled(False)
        self._close_all_button.clicked.connect(self._close_all_sessions)
        side.addWidget(self._close_all_button)
        self._pair_button = QPushButton("用选中的两个账号换课")
        self._pair_button.setObjectName("primary")
        self._pair_button.clicked.connect(self._show_swap)
        self._pair_button.setVisible(False)
        side.addWidget(self._pair_button)

        self._about_button = QPushButton("关于")
        self._about_button.setFixedHeight(26)
        self._about_button.clicked.connect(self._show_about)
        strip.addWidget(self._browser_button)
        strip.addWidget(self._about_button)

        sidebar = QScrollArea()
        sidebar.setWidgetResizable(True)
        sidebar.setFrameShape(QFrame.Shape.NoFrame)
        sidebar.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        sidebar.setWidget(sidebar_content)
        sidebar.setMinimumWidth(300)
        sidebar.setMaximumWidth(360)

        browser_panel = QWidget()
        browser = QVBoxLayout(browser_panel)
        browser.setContentsMargins(0, 0, 0, 0)
        browser.setSpacing(0)

        header = QFrame()
        header.setObjectName("sessionHeader")
        header.setFixedHeight(54)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 7, 12, 7)
        header_layout.setSpacing(9)

        self._session_avatar = QLabel("?")
        self._session_avatar.setFixedSize(34, 34)
        self._session_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._session_avatar.setStyleSheet(
            "background:#e0ebff;color:#1d4ed8;border-radius:17px;"
            "font-size:11px;font-weight:600;"
        )

        current_meta = QVBoxLayout()
        current_meta.setContentsMargins(0, 0, 0, 0)
        current_meta.setSpacing(1)
        self._session_name = QLabel("未打开会话")
        self._session_name.setObjectName("sessionName")
        self._session_name.setMinimumWidth(72)
        self._session_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._session_user = QLabel("点击左侧账号开始")
        self._session_user.setObjectName("sessionUser")
        current_meta.addWidget(self._session_name)
        self._session_user.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        current_meta.addWidget(self._session_user)

        self._session_status = QLabel("未连接")
        self._session_status.setObjectName("sessionStatus")
        self._set_chip(self._session_status, "未连接", "offline")


        self._close_session_button = QPushButton("关闭会话")
        self._close_session_button.setObjectName("closeSession")
        self._close_session_button.setFixedHeight(26)
        self._close_session_button.clicked.connect(self._close_active_session)

        header_layout.addWidget(self._session_avatar)
        header_layout.addLayout(current_meta, 1)
        header_layout.addWidget(self._session_status)

        self._action_buttons["编辑"].setText("编辑账号")
        header_layout.addWidget(self._action_buttons["编辑"])
        header_layout.addWidget(self._login_button)
        header_layout.addWidget(self._close_session_button)
        browser.addWidget(header)
        nav = QFrame(objectName="workNav")
        work_actions = QHBoxLayout(nav)
        work_actions.setContentsMargins(12, 3, 12, 3)
        work_actions.setSpacing(6)
        for control, title in ((self._course_button, "循环选课"), (self._swap_button, "双账号换课"),
                               (self._eval_button, "评教"), (self._export_button, "导出课表")):
            control.setText(title)
            control.setFixedHeight(36)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            work_actions.addWidget(control)
        work_actions.addStretch()
        browser.addWidget(nav)

        bar = QWidget()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(8, 6, 8, 6)
        bar_layout.setSpacing(6)

        self._back_button = QPushButton("‹")
        self._forward_button = QPushButton("›")
        self._reload_button = QPushButton()
        self._reload_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self._reload_button.setToolTip("刷新网页")
        for button in (self._back_button, self._forward_button, self._reload_button):
            button.setFixedSize(30, 28)
            bar_layout.addWidget(button)
        self._back_button.clicked.connect(self._webview_back)
        self._forward_button.clicked.connect(self._webview_forward)
        self._reload_button.clicked.connect(self._webview_reload)

        self._url_combo = QComboBox()
        self._url_combo.setEditable(True)
        self._url_combo.addItems([url for _label, url in SYSTEM_URLS])
        self._url_combo.setCurrentText(self._load_url())
        self._url_combo.setMinimumWidth(132)
        self._url_combo.setMaximumWidth(260)
        self._url_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._url_combo.setToolTip("系统登录地址（会保存为默认地址）")
        if self._url_combo.lineEdit() is not None:
            self._url_combo.lineEdit().setCursorPosition(0)
        self._url_combo.currentTextChanged.connect(self._save_url)
        bar_layout.addWidget(self._url_combo, 1)

        self._page_url = QLineEdit()
        self._page_url.setReadOnly(True)
        self._page_url.setPlaceholderText("当前页面地址")
        self._page_url.setStyleSheet(
            "QLineEdit { background:#f8f9fb; color:#4b5563; font-size:10.5px; }"
        )
        self._page_url.setToolTip("当前会话页面地址")
        bar_layout.addWidget(self._page_url, 1)
        browser.addWidget(bar)

        self._stack = QStackedWidget()
        self._welcome = self._build_welcome()
        self._stack.addWidget(self._welcome)
        # 切换账号会把别的会话隐藏，QtWebEngine 可能因此冻结页面，
        # 后台评教/导出就会停住。每次切换都把带任务的会话重新置为 Active。
        self._stack.currentChanged.connect(self._keep_background_tasks_alive)
        browser.addWidget(self._stack, 1)

        taskbar = QFrame()
        taskbar.setObjectName("taskBar")
        taskbar.setMinimumHeight(38)
        taskbar.setMaximumHeight(190)
        task_layout = QVBoxLayout(taskbar)
        task_layout.setContentsMargins(12, 7, 12, 7)
        task_layout.setSpacing(4)
        task_head = QHBoxLayout()
        task_head.setSpacing(7)
        task_title = QLabel("后台任务")
        task_title.setObjectName("taskTitle")
        self._task_summary = QLabel("暂无任务")
        self._task_summary.setObjectName("taskMeta")
        task_hint = QLabel("切换账号不会中断任务")
        task_hint.setObjectName("taskMeta")
        task_head.addWidget(task_title)
        task_head.addWidget(self._task_summary)
        task_head.addStretch(1)
        task_head.addWidget(task_hint)
        task_layout.addLayout(task_head)

        self._task_scroll = QScrollArea()
        self._task_scroll.setWidgetResizable(True)
        self._task_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._task_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        task_content = QWidget()
        self._task_scroll.setWidget(task_content)
        self._task_rows = QVBoxLayout(task_content)
        self._task_rows.setContentsMargins(0, 0, 0, 0)
        self._task_rows.setSpacing(3)
        task_layout.addWidget(self._task_scroll)
        self._task_scroll.hide()
        browser.addWidget(taskbar)

        splitter.addWidget(sidebar)
        splitter.addWidget(browser_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([310, 870])
        self._course_dock = CourseDock(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._course_dock)
        self._course_dock.setVisible(self.width() >= 1150)
        self._schedule = QDockWidget("学生课表", self)
        self._schedule.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._schedule)
        self._schedule.hide()
        self._schedule_owner = None
        self._schedule_button = QPushButton("查看课表")
        self._schedule_button.clicked.connect(self._show_schedule)
        self._schedule_button.setEnabled(False)
        self._schedule_button.setFixedHeight(36)
        work_actions.insertWidget(3, self._schedule_button)
        self.resizeDocks([self._course_dock], [328], Qt.Orientation.Horizontal)
        self._course_button.setToolTip("打开或恢复右侧选课助手，收起后仍会继续检查")
        self._course_dock.visibilityChanged.connect(self._course_button.setChecked)
        self._course_button.setCheckable(True)
        self._course_button.setChecked(not self._course_dock.isHidden())

    def _show_swap(self) -> None:
        if self._swap_dialog is None:
            self._swap_dialog = SwapDialog(self)
        self._swap_dialog.refresh()
        ids = self._selected_ids()
        if len(ids) == 2:
            self._swap_dialog.prefill(ids)
        self._swap_dialog.showNormal()
        self._swap_dialog.raise_()
        self._swap_dialog.activateWindow()

    def _clear_schedule(self):
        view = self._schedule.widget()
        self._schedule.hide()
        self._schedule_owner = None
        if view is not None:
            view.stop()
            self._schedule.setWidget(None)
            view.deleteLater()

    def _show_schedule(self):
        session = self._active_session()
        if session is None or not session.logged_in:
            return
        if self._schedule_owner is not session:
            self._clear_schedule()
            view = QWebEngineView(session.profile, self._schedule)
            view.setZoomFactor(0.8)
            self._schedule.setWidget(view)
            self._schedule_owner = session
        if not self._course_dock.isFloating():
            self._course_dock.hide()
        self._schedule.setWindowTitle(f"学生课表 · {session.nickname}")
        self._schedule.show()
        self._schedule.raise_()
        self._schedule.widget().load(QUrl(timetable_url(session.base_url)))

    def _show_course(self) -> None:
        self._schedule.hide()
        dock = self._course_dock
        self._course_button.setChecked(True)
        dock.bind(self._active_session())
        dock.show()
        if dock.content.isHidden():
            dock.collapse()
        dock.raise_()

    def _build_welcome(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("从左侧选择一个账号")
        title.setStyleSheet("font-size:20px;font-weight:600;color:#1f2329;")
        text = QLabel(
            "点击「＋ 添加账号」或从「管理」导入 CSV。\n"
            "每个账号独立 Cookie，切换不重登；关闭会话才清除登录状态。"
        )
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setStyleSheet("color:#6b7280;font-size:11.5px;line-height:1.7;")
        hint = QLabel(f"最多同时打开 {MAX_SESSIONS} 个会话")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color:#9ca3af;font-size:10.5px;")
        layout.addWidget(title)
        layout.addSpacing(8)
        layout.addWidget(text)
        layout.addSpacing(8)
        layout.addWidget(hint)
        return widget

    def _build_toast(self) -> None:
        self._toast = QLabel(self)
        self._toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toast.setStyleSheet(
            "background:rgba(31,35,41,0.92);color:#ffffff;border-radius:7px;"
            "padding:7px 12px;font-size:11px;"
        )
        self._toast.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._toast.hide)

    def _show_toast(self, text: str) -> None:
        self._toast.setText(text)
        self._toast.adjustSize()
        self._position_toast()
        self._toast.show()
        self._toast.raise_()
        self._toast_timer.start(2800)

    def _position_toast(self) -> None:
        if not hasattr(self, "_toast"):
            return
        x = max(12, (self.width() - self._toast.width()) // 2)
        y = max(12, self.height() - self._toast.height() - 120)
        self._toast.move(x, y)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_toast") and self._toast.isVisible():
            self._position_toast()

    @staticmethod
    def _set_chip(label: QLabel, text: str, kind: str) -> None:
        label.setText(text)
        label.setProperty("kind", kind)
        label.style().unpolish(label)
        label.style().polish(label)

    # ------------------------------------------------------------------ 账号与会话
    def _ensure_session(self, account_id: int) -> AccountSession | None:
        session = self._sessions.get(account_id)
        if session is not None:
            return session
        if len(self._sessions) >= MAX_SESSIONS:
            QMessageBox.information(
                self,
                "会话已达上限",
                f"最多同时打开 {MAX_SESSIONS} 个会话，请先关闭一个再打开新账号。",
            )
            return None
        account = self._store.get_account(account_id)
        if account is None:
            return None
        base = self._url_combo.currentText().strip() or DEFAULT_LOGIN_URL
        session = AccountSession(
            account_id,
            account["nickname"],
            account["username"],
            base,
            self,
        )
        session.state_changed.connect(self._on_session_state_changed)
        session.login_succeeded.connect(self._on_session_login_succeeded)
        session.login_failed.connect(self._on_session_login_failed)
        session.task_finished.connect(self._on_session_task_finished)
        session.task_status_changed.connect(self._on_session_task_status)
        session.error.connect(self._on_session_error)
        session.pdf_saved.connect(self._on_session_pdf_saved)
        session.view.urlChanged.connect(
            lambda _url, aid=account_id: self._on_session_url_changed(aid)
        )
        session.course.attach_store(self._store)
        self._sessions[account_id] = session
        self._stack.addWidget(session.view)
        self._update_row(account_id)
        self._refresh_session_count()
        self._refresh_taskbar()
        return session

    def _activate_account(self, account_id: int, create: bool = True) -> None:
        account = self._store.get_account(account_id)
        if account is None:
            return
        session = self._sessions.get(account_id)
        if session is None and create:
            session = self._ensure_session(account_id)
            if session is None:
                self._select_active_item()
                return
            session.load_login_page(
                self._url_combo.currentText().strip() or DEFAULT_LOGIN_URL
            )
        previous = self._active_account_id
        self._active_account_id = account_id
        if previous != account_id:
            self._store.set_active_account_id(account_id)
            if previous in self._rows:
                self._rows[previous].set_active(False)
            if account_id in self._rows:
                self._rows[account_id].set_active(True)
        if session is not None:
            self._stack.setCurrentWidget(session.view)
        else:
            self._stack.setCurrentWidget(self._welcome)
        self._refresh_header()
        self._refresh_page_url()
        self._select_active_item()

    def _on_account_activated(self, account_id: int) -> None:
        # 先完成鼠标事件，再切换网页。重复点击已显示的会话无需重新加载。
        session = self._sessions.get(account_id)
        if account_id == self._active_account_id and session is not None and self._stack.currentWidget() is session.view:
            return
        QTimer.singleShot(0, lambda: self._activate_account(account_id, create=True))

    def _select_active_item(self) -> None:
        item = self._account_list.item_for_account(self._active_account_id or -1)
        self._account_list.blockSignals(True)
        try:
            if item is not None:
                self._account_list.setCurrentItem(item)
            else:
                self._account_list.clearSelection()
        finally:
            self._account_list.blockSignals(False)

    def _filter_changed(self, text: str) -> None:
        if self._search.hasFocus() and text:
            self._search_timer.start()
        else:
            self._refresh_accounts()

    def _refresh_accounts(self) -> None:
        self._search_timer.stop()
        query = self._search.text().strip().lower()
        selected = self._active_account_id
        kept_selection = self._account_list.selected_ids()
        scroll = self._account_list.verticalScrollBar().value()
        expanded = self._expanded_groups()
        self._account_list.blockSignals(True)
        self._account_list.setUpdatesEnabled(False)
        try:
            self._account_list.clear()
            self._rows.clear()
            self._group_headers.clear()
            groups = self._store.list_groups()
            accounts = self._store.list_accounts()
            by_group: dict[int | None, list[dict]] = {g["id"]: [] for g in groups}
            by_group[None] = []
            for account in accounts:
                by_group.setdefault(account["group_id"], []).append(account)

            for group in groups:
                self._add_group_item(
                    group["id"],
                    group["name"],
                    by_group.get(group["id"], []),
                    query,
                    expanded,
                    selected,
                )
            self._add_group_item(
                None, "未分组", by_group.get(None, []), query, expanded, selected
            )
        finally:
            self._account_list.blockSignals(False)
            self._account_list.setUpdatesEnabled(True)
        self._account_list.set_selection(kept_selection)
        self._refresh_account_actions()
        self._rebuild_move_menu()
        self._apply_hint(locked=bool(query))
        self._account_list.set_drag_enabled(not query)
        self._account_list.verticalScrollBar().setValue(scroll)
        self._refresh_session_count()
        self._update_selection_ui()

    def _expanded_groups(self) -> set[object]:
        """返回当前处于展开状态的分组，重建列表后按这个集合还原。"""
        expanded: set[object] = set()
        for group in self._account_list.group_items():
            if group.isExpanded():
                expanded.add(self._account_list.group_id_of(group))
        return expanded

    def _remember_expansion(self, item: QTreeWidgetItem) -> None:
        if AccountTree.is_group_item(item):
            key = self._account_list.group_id_of(item)
            self._group_expanded[key] = item.isExpanded()

    def _add_group_item(
        self,
        group_id: int | None,
        name: str,
        accounts: list[dict],
        query: str,
        expanded: set[object],
        selected: int | None,
    ) -> None:
        visible = []
        for account in accounts:
            searchable = (
                f"{name} {account['nickname']} {account['username']} {account['notes']}"
            ).lower()
            if not query or query in searchable:
                visible.append(account)
        if query and not visible:
            return

        online = sum(
            1
            for account in visible
            if account["id"] in self._sessions
            and self._sessions[account["id"]].logged_in
        )
        group_item = QTreeWidgetItem()
        group_item.setData(0, Qt.ItemDataRole.UserRole, -1 if group_id is None else group_id)
        group_item.setSizeHint(0, QSize(0, GROUP_ROW_HEIGHT))
        group_item.setFlags(
            Qt.ItemFlag.ItemIsEnabled
        )
        self._account_list.addTopLevelItem(group_item)
        header = GroupHeaderWidget(group_id, name, len(visible), online)
        header.menu_requested.connect(self._show_group_menu)
        self._account_list.setItemWidget(group_item, 0, header)
        if query:
            group_item.setExpanded(bool(visible))
        else:
            group_item.setExpanded(self._group_expanded.get(group_id, True))

        for account in visible:
            item = QTreeWidgetItem()
            item.setData(0, Qt.ItemDataRole.UserRole, int(account["id"]))
            item.setSizeHint(0, QSize(0, ACCOUNT_ROW_HEIGHT))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            group_item.addChild(item)

            row = AccountRow(account["nickname"], account["username"])
            session = self._sessions.get(account["id"])
            if session is not None:
                row.set_status(session.status_text(), session.status_kind())
            else:
                row.set_status("未登录", "offline")
            row.set_active(account["id"] == self._active_account_id)
            self._account_list.setItemWidget(item, 0, row)
            self._rows[account["id"]] = row
            self._group_headers[account["id"]] = (header, len(visible))
            if account["id"] == selected:
                self._account_list.setCurrentItem(item)


    def _apply_hint(self, locked: bool) -> None:
        """搜索时把底部提示换成橙色锁定说明，不额外占高度。"""
        self._hint_label.setText(HINT_LOCKED_TEXT if locked else HINT_TEXT)
        self._hint_label.setStyleSheet(
            HINT_LOCKED_STYLE if locked else HINT_STYLE
        )

    # ------------------------------------------------------------------ 分组
    def _build_group_menu(self, group_id: int) -> QMenu:
        """分组标题的 ⋯ 菜单：重命名 / 删除。

        用 triggered 连接而不是比较 exec() 的返回值——PySide 返回的 QAction
        包装对象不保证与 addAction() 返回的是同一个 Python 对象，`is` 比较会失效，
        表现就是「点重命名分组没反应」。
        """
        menu = QMenu(self)
        rename = menu.addAction("重命名分组")
        rename.triggered.connect(
            lambda _checked=False, gid=group_id: self._rename_group(gid)
        )
        menu.addSeparator()
        delete = menu.addAction("删除分组")
        delete.triggered.connect(
            lambda _checked=False, gid=group_id: self._delete_group(gid)
        )
        return menu

    def _show_group_menu(self, group_id: int | None) -> None:
        if group_id is None:
            return
        self._build_group_menu(group_id).exec(QCursor.pos())

    def _create_group(self) -> None:
        name, ok = QInputDialog.getText(
            self, "新建分组", "分组名称：", text="新建分组"
        )
        if not ok:
            return
        name = name.strip()
        if not name:
            QMessageBox.information(self, "提示", "分组名称不能为空")
            return
        if self._group_name_taken(name):
            QMessageBox.information(self, "提示", f"已有同名分组：{name}")
            return
        self._store.create_group(name)
        self._refresh_accounts()
        self._show_toast(f"已新建分组：{name}")

    def _rename_group(self, group_id: int) -> None:
        group = next(
            (g for g in self._store.list_groups() if g["id"] == group_id), None
        )
        if group is None:
            return
        name, ok = QInputDialog.getText(
            self, "重命名分组", "分组名称：", text=str(group["name"])
        )
        if not ok:
            return
        name = name.strip()
        if not name:
            QMessageBox.information(self, "提示", "分组名称不能为空")
            return
        if name != group["name"] and self._group_name_taken(name):
            QMessageBox.information(self, "提示", f"已有同名分组：{name}")
            return
        self._store.rename_group(group_id, name)
        self._refresh_accounts()
        self._show_toast(f"分组已重命名为：{name}")

    def _delete_group(self, group_id: int) -> None:
        group = next(
            (g for g in self._store.list_groups() if g["id"] == group_id), None
        )
        if group is None:
            return
        count = len(self._store.list_accounts_in_group(group_id))
        text = f"删除分组「{group['name']}」？"
        if count:
            text += f"\n\n组内 {count} 个账号会移到「未分组」，会话与正在运行的任务不受影响。"
        else:
            text += "\n\n该分组没有账号。"
        answer = QMessageBox.question(
            self,
            "删除分组",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._store.delete_group(group_id)
        self._refresh_accounts()
        self._show_toast(
            f"已删除分组，{count} 个账号移到未分组" if count else "已删除分组"
        )

    def _group_name_taken(self, name: str) -> bool:
        return any(g["name"] == name for g in self._store.list_groups())

    def _selected_ids(self) -> list[int]:
        return self._account_list.selected_ids()

    def _on_selection_changed(self, _ids: list[int]) -> None:
        self._update_selection_ui()

    def _refresh_batch_labels(self) -> None:
        chosen = len(self._selected_ids())
        self._batch_eval_button.setText(
            f"批量评教选中（{chosen}）"
            if chosen
            else "批量评教（已登录账号）"
        )
        self._close_all_button.setText("批量关闭会话")
        if self._batch_login_active:
            self._login_all_button.setText("登录中…")
            self._login_all_button.setEnabled(False)
        elif chosen:
            self._login_all_button.setText(f"登录选中（{chosen}）")
            self._login_all_button.setEnabled(any(
                aid not in self._sessions or self._sessions[aid].state == STATE_OFFLINE
                for aid in self._account_list._selected
            ))
        else:
            offline = self._offline_account_ids()
            self._login_all_button.setText("全部登录" if offline else "全部已登录")
            self._login_all_button.setEnabled(bool(offline))
        self._close_all_button.setEnabled(bool(self._sessions))

    def _update_selection_ui(self) -> None:
        ids = self._selected_ids()
        count = len(ids)
        self._pair_button.setVisible(count == 2)
        self._refresh_batch_eval_button()
        self._selection_label.setText(
            f"已选 {count} 个账号" if count else SELECTION_HINT_TEXT
        )
        self._selection_label.setStyleSheet(
            "color:#1d4ed8;font-size:9.5px;font-weight:600;"
            if count
            else "color:#6b7280;font-size:9.5px;"
        )
        self._clear_selection_button.setEnabled(count > 0)
        self._move_group_button.setEnabled(count > 0)
        self._refresh_batch_labels()

    def _clear_selection(self) -> None:
        self._account_list.clear_selection()

    def _rebuild_move_menu(self) -> None:
        menu = self._move_group_button.menu()
        menu.clear()
        for group in self._store.list_groups():
            action = menu.addAction(str(group["name"]))
            action.triggered.connect(
                lambda _checked=False, gid=int(group["id"]): self._move_selected_to(gid)
            )
        menu.addSeparator()
        ungrouped = menu.addAction("未分组")
        ungrouped.triggered.connect(lambda _checked=False: self._move_selected_to(None))

    def _show_account_menu(self, pos) -> None:
        item = self._account_list.itemAt(pos)
        if item is None or AccountTree.is_group_item(item):
            return
        account_id = int(item.data(0, Qt.ItemDataRole.UserRole))
        if not self._account_list.is_selected(account_id):
            self._account_list.select_only(account_id)
        menu = QMenu(self)
        move_menu = menu.addMenu("移到分组")
        for group in self._store.list_groups():
            action = move_menu.addAction(str(group["name"]))
            action.triggered.connect(
                lambda _checked=False, gid=int(group["id"]): self._move_selected_to(gid)
            )
        move_menu.addSeparator()
        to_ungrouped = move_menu.addAction("未分组")
        to_ungrouped.triggered.connect(lambda _checked=False: self._move_selected_to(None))
        menu.addSeparator()
        group_id = self._store.get_account(account_id)["group_id"]
        select_group = menu.addAction("全选本组")
        select_group.triggered.connect(
            lambda _checked=False, gid=group_id: self._account_list.select_group(gid)
        )
        clear = menu.addAction("取消选择")
        clear.triggered.connect(self._clear_selection)
        menu.exec(self._account_list.viewport().mapToGlobal(pos))

    def _push_undo(self) -> None:
        self._undo_stack.append(self._store.layout_snapshot())
        if len(self._undo_stack) > UNDO_LIMIT:
            self._undo_stack.pop(0)

    def _undo(self) -> None:
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit)):
            return  # 正在输入文字时，Ctrl+Z 应该撤输入而不是撤分组
        if not self._undo_stack:
            self._show_toast("没有可撤销的操作")
            return
        snapshot = self._undo_stack.pop()
        self._store.restore_layout(snapshot)
        self._refresh_accounts()
        self._show_toast("已撤销上一次分组调整")

    def _move_selected_to(self, group_id: int | None) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        self._push_undo()
        for account_id in ids:
            self._store.set_account_group(account_id, group_id)
        existing = [
            int(item["id"])
            for item in self._store.list_accounts_in_group(group_id)
            if int(item["id"]) not in ids
        ]
        self._store.reorder_accounts(existing + ids)
        self._refresh_accounts()
        target = (
            "未分组"
            if group_id is None
            else next(
                (str(g["name"]) for g in self._store.list_groups() if g["id"] == group_id),
                "",
            )
        )
        self._show_toast(
            f"已把 {len(ids)} 个账号移到「{target}」"
            if len(ids) > 1
            else f"{self._store.get_account(ids[0])['nickname']} → 「{target}」"
        )

    def _on_accounts_dropped(
        self, account_ids: list[int], group_id: int | None, index: int
    ) -> None:
        """拖动松手：必要时换组，再按落点重排目标组顺序。"""
        if not account_ids:
            return
        self._push_undo()
        for account_id in account_ids:
            account = self._store.get_account(account_id)
            if account is None:
                continue
            self._store.set_account_group(account_id, group_id)
        ids = [
            int(item["id"])
            for item in self._store.list_accounts_in_group(group_id)
            if int(item["id"]) not in account_ids
        ]
        index = max(0, min(index, len(ids)))
        ids[index:index] = list(account_ids)
        self._store.reorder_accounts(ids)
        self._refresh_accounts()
        target = (
            "未分组"
            if group_id is None
            else next(
                (str(g["name"]) for g in self._store.list_groups() if g["id"] == group_id),
                "",
            )
        )
        self._show_toast(
            f"已把 {len(account_ids)} 个账号移到「{target}」"
            if len(account_ids) > 1
            else f"{self._store.get_account(account_ids[0])['nickname']} → 「{target}」"
        )

    def _on_group_dropped(self, ordered_ids: list[int]) -> None:
        if not ordered_ids:
            return
        self._push_undo()
        self._store.reorder_groups(ordered_ids)
        self._refresh_accounts()
        self._show_toast("分组顺序已保存")

    def _refresh_account_actions(self) -> None:
        """没有账号时，复制/编辑/删除这些按账号的动作直接置灰。"""
        has_accounts = bool(self._store.list_accounts())
        for text in ("复制用户名", "复制密码", "编辑", "删除"):
            button = self._action_buttons.get(text)
            if button is not None:
                button.setEnabled(has_accounts)

    def _update_row(self, account_id: int) -> None:
        row = self._rows.get(account_id)
        if row is None:
            return
        session = self._sessions.get(account_id)
        if session is not None:
            row.set_status(session.status_text(), session.status_kind())
        else:
            row.set_status("未登录", "offline")
        row.set_active(account_id == self._active_account_id)
        header, count = self._group_headers[account_id]
        online = sum(1 for aid, current in self._sessions.items()
                     if current.logged_in and self._group_headers.get(aid, (None,))[0] is header)
        header.set_counts(count, online)

    def _refresh_session_count(self) -> None:
        count = len(self._sessions)
        self._session_count.setText(
            f"已开会话 {count} / {MAX_SESSIONS} · 独立 Cookie"
        )
        self._refresh_batch_labels()

    def _offline_account_ids(self) -> list[int]:
        selected = set(self._selected_ids())
        result: list[int] = []
        for account in self._store.list_accounts():
            account_id = int(account["id"])
            if selected and account_id not in selected:
                continue
            session = self._sessions.get(account_id)
            if session is None or session.state == STATE_OFFLINE:
                result.append(account_id)
        return result

    def _active_session(self) -> AccountSession | None:
        if self._active_account_id is None:
            return None
        return self._sessions.get(self._active_account_id)

    def _refresh_header(self) -> None:
        session = self._active_session()
        if self._schedule_owner and (self._schedule_owner is not session or not session.logged_in):
            self._clear_schedule()
        self._schedule_button.setEnabled(bool(session and session.logged_in))
        self._login_button.setVisible(not (session and session.logged_in))
        self._session_status.setVisible(bool(session and session.logged_in))
        self._course_dock.bind(session)
        if session is None:
            self._session_name.setText("未打开会话")
            self._session_user.setText("点击左侧账号开始")
            self._session_avatar.setText("?")
            self._set_chip(self._session_status, "未连接", "offline")
            self._close_session_button.setEnabled(False)
            self._login_button.setText("打开并登录")
            self._login_button.setEnabled(False)
            self._login_button.setStyleSheet("")
            self._export_button.setEnabled(False)
            self._eval_button.setEnabled(False)
            self._back_button.setEnabled(False)
            self._forward_button.setEnabled(False)
            self._reload_button.setEnabled(False)
            self._refresh_batch_eval_button()
            return

        self._session_name.setText(session.nickname)
        self._session_user.setText(session.username)
        self._session_user.setToolTip(session.username)
        self._session_name.setToolTip(session.nickname)
        self._session_avatar.setText(account_initial(session.nickname))
        self._set_chip(
            self._session_status, session.status_text(), session.status_kind()
        )
        self._close_session_button.setEnabled(True)

        if session.state == STATE_LOGGING:
            self._login_button.setText("正在登录…")
            self._login_button.setEnabled(False)
            self._login_button.setStyleSheet(
                "background:#e0ebff;color:#1d4ed8;border:1px solid #b5e6de;"
                "font-weight:600;padding:6px 10px;"
            )
        elif session.logged_in:
            self._login_button.setText("已登录 · 会话保留")
            self._login_button.setEnabled(False)
            self._login_button.setStyleSheet(
                "background:#e9f7ef;color:#15803d;border:1px solid #c7ead4;"
                "font-weight:600;padding:6px 10px;"
            )
        else:
            self._login_button.setText("打开并登录")
            self._login_button.setEnabled(True)
            self._login_button.setStyleSheet("")

        can_task = session.state == STATE_ONLINE and not session.is_busy
        self._export_button.setEnabled(can_task)
        self._eval_button.setEnabled(can_task)
        for button in (self._back_button, self._forward_button, self._reload_button):
            button.setEnabled(getattr(session, "task", None) not in ("选课", "换课"))
        self._refresh_batch_eval_button()

    def _refresh_batch_eval_button(self) -> None:
        selected = self._account_list._selected
        self._batch_eval_button.setEnabled(any(
            (not selected or aid in selected) and session.state == STATE_ONLINE and not session.is_busy
            for aid, session in self._sessions.items()
        ))

    # ------------------------------------------------------------------ 登录
    def _follow_single_selection(self) -> None:
        """单账号动作以「选中」为准：选中了别的账号就先切过去。"""
        ids = self._selected_ids()
        if len(ids) == 1 and ids[0] != self._active_account_id:
            self._activate_account(ids[0], create=True)

    def _open_and_login(self) -> None:
        self._follow_single_selection()
        session = self._active_session()
        if session is None:
            self._show_toast("请先在左侧选择一个账号")
            return
        if session.state == STATE_LOGGING or session.is_busy:
            self._show_toast("该账号正在运行任务，请稍候")
            return
        if session.logged_in:
            self._show_toast("该账号已登录，切换不会重新登录")
            return
        account = self._store.get_account(session.account_id)
        if account is None:
            self._refresh_accounts()
            return
        try:
            password = self._store.get_password(session.account_id)
        except EncryptionError as exc:
            QMessageBox.critical(self, "错误", f"无法解密密码：{exc}")
            return
        base = self._url_combo.currentText().strip() or DEFAULT_LOGIN_URL
        if not session.begin_login(account["username"], password, base):
            self._show_toast("该账号正在运行任务，暂时不能登录")

    def _open_in_default_browser(self) -> None:
        url = external_login_url(self._url_combo.currentText())
        self._save_url(url)
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(
                self, "打开失败", "无法调用系统默认浏览器，请检查系统设置。"
            )

    def _login_all(self) -> None:
        """同时打开选中的多个账号：所有会话一次性启动登录，互不排队。"""
        if self._batch_login_active:
            self._show_toast("正在批量登录，请稍候")
            return
        targets = self._offline_account_ids()
        chosen = len(self._selected_ids())
        if not targets:
            self._show_toast("选中的账号都已登录" if chosen else "所有账号都已登录")
            return
        available = MAX_SESSIONS - len(self._sessions)
        if available <= 0:
            QMessageBox.information(
                self,
                "会话已达上限",
                f"最多同时打开 {MAX_SESSIONS} 个会话，请先关闭一个。",
            )
            return
        overflow = targets[available:]
        targets = targets[:available]
        answer = QMessageBox.question(
            self,
            "登录选中账号" if chosen else "全部登录",
            f"将同时打开{('选中的 ' if chosen else ' ')}{len(targets)} 个账号。\n"
            "每个账号建立独立会话并并行登录，登录期间可以继续用当前账号。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._batch_login_active = True
        self._batch_login_pending = set()
        self._batch_login_results = []
        self._batch_login_current_id = None
        self._batch_login_timeout.start(BATCH_LOGIN_TIMEOUT_MS)
        for index, account_id in enumerate(targets):
            # 轻微错开，避免 N 个页面同一瞬间抢网络；整体仍是并行登录
            QTimer.singleShot(
                index * BATCH_LOGIN_STAGGER_MS,
                lambda aid=account_id: self._launch_batch_login(aid),
            )
        if overflow:
            names = "、".join(
                str(a["nickname"])
                for a in (self._store.get_account(i) for i in overflow)
                if a
            )
            self._show_toast(f"会话上限 {MAX_SESSIONS} 个，暂未打开：{names}")
        self._refresh_session_count()

    def _launch_batch_login(self, account_id: int) -> None:
        """给单个账号建会话并开始登录（并行批次里的一个）。"""
        if not self._batch_login_active:
            return
        account = self._store.get_account(account_id)
        self._batch_login_pending.add(account_id)
        if account is None:
            self._record_batch_login(account_id, False, "账号已删除")
            return
        session = self._sessions.get(account_id)
        if session is None:
            session = self._ensure_session(account_id)
        if session is None:
            self._record_batch_login(account_id, False, "会话已达上限")
            return
        if session.logged_in:
            self._record_batch_login(account_id, True, "已登录")
            return
        if session.is_busy or session.state == STATE_LOGGING:
            self._record_batch_login(account_id, False, "正在运行其他任务")
            return
        try:
            password = self._store.get_password(account_id)
        except EncryptionError:
            self._record_batch_login(account_id, False, "无法解密密码")
            return
        base = self._url_combo.currentText().strip() or DEFAULT_LOGIN_URL
        self._batch_login_current_id = account_id
        if not session.begin_login(account["username"], password, base):
            self._record_batch_login(account_id, False, "无法开始登录")

    def _record_batch_login(self, account_id: int, success: bool, message: str) -> None:
        """收到某个账号的登录结果；重复信号只记一次。"""
        if not self._batch_login_active:
            return
        if account_id not in self._batch_login_pending:
            return
        self._batch_login_pending.discard(account_id)
        account = self._store.get_account(account_id)
        name = account["nickname"] if account else str(account_id)
        self._batch_login_results.append((name, success, message))
        if not self._batch_login_pending:
            QTimer.singleShot(300, self._finish_batch_login)

    def _finish_batch_login(self) -> None:
        if not self._batch_login_active:
            return
        self._batch_login_timeout.stop()
        for account_id in sorted(self._batch_login_pending):
            account = self._store.get_account(account_id)
            name = account["nickname"] if account else str(account_id)
            self._batch_login_results.append((name, False, "登录超时"))
        self._batch_login_pending.clear()
        self._batch_login_active = False
        self._batch_login_current_id = None
        self._refresh_session_count()
        failures = [item for item in self._batch_login_results if not item[1]]
        if failures:
            detail = "\n".join(
                f"· {name}：{message or '登录失败'}" for name, _ok, message in failures
            )
            QMessageBox.warning(
                self,
                "批量登录完成",
                f"成功 {len(self._batch_login_results) - len(failures)} 个，"
                f"失败 {len(failures)} 个：\n{detail}",
            )
        else:
            self._show_toast(f"{len(self._batch_login_results)} 个账号已同时登录")

    # ------------------------------------------------------------------ 导出与评教
    def _open_timetable(self) -> None:
        self._follow_single_selection()
        session = self._active_session()
        if session is None:
            self._show_toast("请先在左侧选择一个账号")
            return
        if not session.logged_in:
            self._show_toast("请先登录该账号")
            return
        if session.is_busy:
            self._show_toast(f"该账号正在运行「{session.task}」")
            return
        session.start_timetable_export()

    def _open_evaluation(self) -> None:
        self._follow_single_selection()
        session = self._active_session()
        if session is None:
            self._show_toast("请先在左侧选择一个账号")
            return
        if not session.logged_in:
            self._show_toast("请先登录该账号")
            return
        if session.is_busy:
            self._show_toast(f"该账号正在运行「{session.task}」")
            return
        box = QMessageBox(self)
        box.setWindowTitle("启动评教助手？")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            f"将为「{session.nickname}」打开学生评教并注入「评教助手」。\n\n"
            "脚本会把各项指标全部选为「优秀」并逐位提交，评教结果会真实保存。"
        )
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.button(QMessageBox.StandardButton.Yes).setText("继续")
        box.button(QMessageBox.StandardButton.No).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        session.start_evaluation(auto_start=True)

    def _batch_eval_targets(self) -> list[AccountSession]:
        targets, _skipped = self._batch_eval_scope()
        return targets

    def _batch_eval_scope(self) -> tuple[list[AccountSession], list[tuple[str, str]]]:
        """返回（可同时评教的会话，被跳过的账号及原因）。

        评教只能在「已开会话且已登录」的账号上跑，所以选中的账号里没开会话的
        必须先登录——这里把原因明确列出来，避免用户以为批量没生效。
        """
        selected = set(self._selected_ids())
        targets: list[AccountSession] = []
        skipped: list[tuple[str, str]] = []
        for account in self._store.list_accounts():
            account_id = int(account["id"])
            if selected and account_id not in selected:
                continue
            session = self._sessions.get(account_id)
            if session is None:
                skipped.append((str(account["nickname"]), "还没有打开会话"))
            elif session.state != STATE_ONLINE:
                skipped.append((str(account["nickname"]), "未登录"))
            elif session.is_busy:
                skipped.append((str(account["nickname"]), f"正在运行「{session.task}」"))
            else:
                targets.append(session)
        return targets, skipped

    def _batch_evaluate(self) -> None:
        targets, skipped = self._batch_eval_scope()
        chosen = len(self._selected_ids())
        if not targets:
            detail = ""
            if skipped:
                detail = "\n\n" + "\n".join(
                    f"· {name}：{reason}" for name, reason in skipped[:6]
                )
            QMessageBox.information(
                self,
                "无法开始评教",
                ("选中的账号里没有可评教的会话。" if chosen else "没有可评教的账号。")
                + "评教需要先登录（打开会话）并保持在线。"
                + detail,
            )
            return

        names = "、".join(s.nickname for s in targets)
        box = QMessageBox(self)
        box.setWindowTitle("批量评教选中账号" if chosen else "批量评教")
        box.setIcon(QMessageBox.Icon.Warning)
        text = f"将为以下 {len(targets)} 个账号同时启动评教：\n{names}\n\n"
        if skipped:
            text += (
                f"另有 {len(skipped)} 个账号无法评教："
                + "；".join(f"{name}（{reason}）" for name, reason in skipped[:5])
                + ("…" if len(skipped) > 5 else "")
                + "\n\n"
            )
        text += "评教结果会真实保存，请确认这些账号都已完成核对。"
        box.setText(text)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.button(QMessageBox.StandardButton.Yes).setText("同时开始")
        box.button(QMessageBox.StandardButton.No).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        self._batch_eval_active = True
        started = 0
        for session in targets:
            # 同一轮里全部启动，不再逐个错开，才叫「同时」
            if self._start_batch_eval_session(session):
                started += 1
            for _ in range(1):
                QApplication.processEvents()
        self._keep_background_tasks_alive()
        if started:
            hint = f"已同时启动 {started} 个评教"
            if skipped:
                hint += f"，{len(skipped)} 个账号未参与"
            self._show_toast(hint)
        else:
            self._batch_eval_active = False
            QMessageBox.warning(
                self, "评教未启动", "选中的账号都没能开始评教，请检查登录状态后重试。"
            )

    def _start_batch_eval_session(self, session: AccountSession) -> bool:
        """启动单个会话的评教前确认它还在，避免关闭会话后操作已销毁的视图。"""
        if self._sessions.get(session.account_id) is not session:
            return False
        session.keep_alive()
        return bool(session.start_evaluation(auto_start=True, quiet=True))

    def _keep_background_tasks_alive(self) -> None:
        for session in self._sessions.values():
            if session.task:
                session.keep_alive()

    # ------------------------------------------------------------------ 会话信号
    def _on_session_state_changed(self, account_id: int) -> None:
        self._update_row(account_id)
        if account_id == self._active_account_id:
            self._refresh_header()
            self._refresh_page_url()
        else:
            self._refresh_batch_eval_button()
        self._refresh_taskbar()
        self._refresh_session_count()

    def _on_session_url_changed(self, account_id: int) -> None:
        if account_id == self._active_account_id:
            self._refresh_page_url()

    def _refresh_page_url(self) -> None:
        session = self._active_session()
        self._page_url.setText(
            session.view.url().toString() if session is not None else ""
        )
        self._page_url.setCursorPosition(0)

    def _on_session_login_succeeded(self, account_id: int) -> None:
        session = self._sessions.get(account_id)
        if session is None:
            return
        self._update_row(account_id)
        if self._batch_login_active:
            self._record_batch_login(account_id, True, "")
        else:
            self._show_toast(f"{session.nickname} 已登录，独立会话已建立")

    def _on_session_login_failed(self, account_id: int, message: str) -> None:
        session = self._sessions.get(account_id)
        name = session.nickname if session else str(account_id)
        self._update_row(account_id)
        if self._batch_login_active:
            self._record_batch_login(account_id, False, message)
        else:
            QMessageBox.warning(self, "登录失败", f"{name}：{message}")

    def _on_session_task_finished(
        self, account_id: int, task: str, success: bool
    ) -> None:
        session = self._sessions.get(account_id)
        name = session.nickname if session else str(account_id)
        self._update_row(account_id)
        self._refresh_header()
        self._refresh_taskbar()
        if task == "评教":
            if not any(s.task == "评教" for s in self._sessions.values()):
                self._batch_eval_active = False
        if success:
            self._show_toast(f"{name} · {task}完成")
        else:
            self._show_toast(f"{name} · {task}已停止")

    def _on_session_task_status(self, account_id: int, text: str) -> None:
        label = self._task_detail_labels.get(account_id)
        if label is not None:
            label.setText(text)
            label.setToolTip(text)

    def _on_session_error(self, account_id: int, title: str, message: str) -> None:
        session = self._sessions.get(account_id)
        name = session.nickname if session else str(account_id)
        if self._batch_eval_active:
            self._show_toast(f"{name}：{message}")
            return
        QMessageBox.warning(self, title, f"{name}：\n{message}")

    def _on_session_pdf_saved(self, account_id: int, path: str) -> None:
        session = self._sessions.get(account_id)
        name = session.nickname if session else str(account_id)
        self._show_toast(f"{name} 课表已保存：{Path(path).name}")

    # ------------------------------------------------------------------ 任务栏
    def _refresh_taskbar(self) -> None:
        while self._task_rows.count():
            item = self._task_rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._task_detail_labels.clear()

        tasks = [s for s in self._sessions.values() if s.task]
        self._task_summary.setText(
            f"{len(tasks)} 个运行中" if tasks else "暂无任务"
        )
        self._task_scroll.setVisible(bool(tasks))
        if not tasks:
            return
        self._task_scroll.setFixedHeight(min(len(tasks), 3) * 41)

        for session in tasks:
            row = QFrame()
            row.setObjectName("taskRow")
            layout = QHBoxLayout(row)
            layout.setContentsMargins(6, 3, 6, 3)
            layout.setSpacing(7)

            dot = QLabel("●")
            dot.setStyleSheet(
                "color:#c2410c;font-size:9px;"
                if session.task == "评教"
                else "color:#16a34a;font-size:9px;"
            )
            dot.setFixedWidth(10)

            name = QPushButton(f"{session.nickname} · {session.task}")
            name.setObjectName("taskName")
            name.setCursor(Qt.CursorShape.PointingHandCursor)
            name.clicked.connect(
                lambda _checked=False, aid=session.account_id: self._activate_account(aid)
            )
            name.setFixedWidth(170)
            name.setToolTip("切换到该账号")

            detail = QLabel(session.detail)
            detail.setObjectName("taskMeta")
            detail.setToolTip(session.detail)
            detail.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
            self._task_detail_labels[session.account_id] = detail

            progress = QProgressBar()
            progress.setObjectName("taskProgress")
            progress.setProperty(
                "kind", "export" if session.task == "导出课表" else "eval"
            )
            progress.setRange(0, 0)
            progress.setTextVisible(False)
            progress.setFixedSize(90, 6)

            stop = QPushButton("停止")
            stop.setObjectName("stopTask")
            stop.setCursor(Qt.CursorShape.PointingHandCursor)
            stop.setFixedHeight(22)
            stop.clicked.connect(
                lambda _checked=False, s=session: s.stop_task()
            )

            layout.addWidget(dot)
            layout.addWidget(name)
            layout.addWidget(detail, 1)
            layout.addWidget(progress)
            layout.addWidget(stop)
            self._task_rows.addWidget(row)

    # ------------------------------------------------------------------ 导航与关闭
    def _webview_back(self) -> None:
        session = self._active_session()
        if session is not None:
            session.view.back()

    def _webview_forward(self) -> None:
        session = self._active_session()
        if session is not None:
            session.view.forward()

    def _webview_reload(self) -> None:
        session = self._active_session()
        if session is not None:
            session.view.reload()

    def _close_active_session(self) -> None:
        session = self._active_session()
        if session is None:
            self._show_toast("当前没有打开的会话")
            return
        if session.is_busy:
            answer = QMessageBox.question(
                self,
                "关闭会话？",
                f"{session.nickname} 正在运行「{session.task}」。"
                "关闭会话会同时停止该任务。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        account_id = session.account_id
        view = session.view
        self._stack.removeWidget(view)
        if self._schedule_owner is session:
            self._clear_schedule()
        session.close()
        self._sessions.pop(account_id, None)
        if self._active_account_id == account_id:
            remaining = next(iter(self._sessions), None)
            if remaining is not None:
                self._active_account_id = remaining
                self._store.set_active_account_id(remaining)
                self._stack.setCurrentWidget(self._sessions[remaining].view)
            else:
                self._stack.setCurrentWidget(self._welcome)
        self._refresh_accounts()
        self._refresh_header()
        self._refresh_page_url()
        self._refresh_taskbar()
        self._refresh_session_count()
        self._select_active_item()
        self._show_toast("会话已关闭，Cookie 已清除")

    def _close_all_sessions(self) -> None:
        # 「批量关闭」始终针对所有已打开的会话，与多选无关
        targets = list(self._sessions)
        count = len(targets)
        if not count:
            self._show_toast("当前没有打开的会话")
            return
        busy = sum(
            1 for account_id in targets if self._sessions[account_id].is_busy
        )
        text, warning = close_all_prompt(count, busy)
        box = QMessageBox(self)
        box.setWindowTitle("批量关闭会话？")
        box.setIcon(
            QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Question
        )
        box.setText(text)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.button(QMessageBox.StandardButton.Yes).setText("全部关闭")
        box.button(QMessageBox.StandardButton.No).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        # 先打断批量队列，避免关闭后又被自动重建会话。
        self._batch_login_active = False
        self._batch_login_queue.clear()
        self._batch_login_current_id = None
        self._batch_login_pending.clear()
        self._batch_login_timeout.stop()
        self._batch_eval_active = False

        for account_id in targets:
            session = self._sessions.pop(account_id)
            self._stack.removeWidget(session.view)
            if self._schedule_owner is session:
                self._clear_schedule()
            session.close()
        if self._active_account_id not in self._sessions:
            self._active_account_id = None
        if self._active_account_id is None:
            self._stack.setCurrentWidget(self._welcome)
        else:
            self._stack.setCurrentWidget(self._sessions[self._active_account_id].view)
        self._page_url.clear()
        self._refresh_accounts()
        self._refresh_header()
        self._refresh_taskbar()
        self._select_active_item()
        self._show_toast(f"已关闭 {count} 个会话，Cookie 已清除")

    def _show_welcome(self) -> None:
        self._stack.setCurrentWidget(self._welcome)
        self._active_account_id = None
        self._page_url.clear()
        self._refresh_header()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._swap_dialog is not None:
            self._swap_dialog.shutdown()
        self._course_dock.bind(None)
        for session in list(self._sessions.values()):
            if self._schedule_owner is session:
                self._clear_schedule()
            session.close()
        self._sessions.clear()
        super().closeEvent(event)

    # ------------------------------------------------------------------ 账号操作
    def _picked_account_id(self, action: str = "操作") -> int | None:
        """取「当前要操作的账号」：优先多选框里的单个，其次当前账号。

        注意不能用 QTreeWidgetItem.data(role)，QTreeWidgetItem 的 data 需要 column。
        """
        ids = self._selected_ids()
        if len(ids) == 1:
            return ids[0]
        if len(ids) > 1:
            QMessageBox.information(
                self,
                "提示",
                f"一次只能{action}一个账号，当前选中了 {len(ids)} 个。\n"
                "请只保留一个勾选，或先「清除」选择。",
            )
            return None
        if self._active_account_id is not None:
            return self._active_account_id
        QMessageBox.information(self, "提示", "请先在列表中选择一个账号")
        return None

    def _selected_account_id(self) -> int | None:
        return self._picked_account_id()

    def _load_url(self) -> str:
        saved = self._store.get_setting("login_url")
        if saved:
            return saved
        self._store.set_setting("login_url", DEFAULT_LOGIN_URL)
        return DEFAULT_LOGIN_URL

    def _save_url(self, text: str | None = None) -> None:
        value = (text if text is not None else self._url_combo.currentText()).strip()
        self._store.set_setting("login_url", value or DEFAULT_LOGIN_URL)

    def _add_account(self) -> None:
        existing = {
            str(account["username"]): str(account["nickname"])
            for account in self._store.list_accounts()
        }
        dialog = AccountDialog(
            self, "添加账号", existing_usernames=existing
        )
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result:
            self._store.add_account(**dialog.result)
            self._undo_stack.clear()
            self._refresh_accounts()

    def _edit_account(self) -> None:
        account_id = self._picked_account_id("编辑")
        if account_id is None:
            return
        account = self._store.get_account(account_id)
        if account is None:
            self._refresh_accounts()
            return
        try:
            password = self._store.get_password(account_id)
        except EncryptionError as exc:
            QMessageBox.critical(self, "错误", f"无法解密密码：{exc}")
            return
        dialog = AccountDialog(
            self,
            "编辑账号",
            initial={**account, "password": password},
            existing_usernames={
                str(item["username"]): str(item["nickname"])
                for item in self._store.list_accounts()
                if item["id"] != account_id
            },
        )
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result:
            session = self._sessions.get(account_id)
            changed = (dialog.result["username"] != account["username"]
                       or dialog.result["password"] != password)
            if changed and session and (session.is_busy or session.state == STATE_LOGGING):
                QMessageBox.warning(self, "账号使用中", "请等登录或任务结束后再修改学号或密码。")
                return
            self._store.update_account(account_id, **dialog.result)
            if session and changed:
                self._sessions.pop(account_id)
                self._stack.removeWidget(session.view)
                if self._schedule_owner is session:
                    self._clear_schedule()
                session.close()
                if account_id == self._active_account_id:
                    self._stack.setCurrentWidget(self._welcome)
                    self._refresh_page_url()
                self._refresh_session_count()
                self._refresh_taskbar()
                self._show_toast("登录信息已修改，请重新登录")
            elif session is not None:
                session.update_identity(
                    dialog.result["nickname"], dialog.result["username"]
                )
            self._refresh_accounts()
            if account_id == self._active_account_id:
                self._refresh_header()

    def _delete_account(self) -> None:
        ids = self._selected_ids()
        if not ids:
            if self._active_account_id is None:
                QMessageBox.information(self, "提示", "请先在列表中选择一个账号")
                return
            ids = [self._active_account_id]
        accounts = [a for a in (self._store.get_account(i) for i in ids) if a]
        if not accounts:
            self._refresh_accounts()
            return
        names = "、".join(str(a["nickname"]) for a in accounts[:5])
        if len(accounts) > 5:
            names += f" 等 {len(accounts)} 个"
        busy = sum(
            1
            for account_id in ids
            if account_id in self._sessions and self._sessions[account_id].is_busy
        )
        text = f"确定删除 {names}？此操作不可撤销。"
        if any(account_id in self._sessions for account_id in ids):
            text += "\n\n这些账号已打开的会话会同时关闭。"
        if busy:
            text += f"\n其中 {busy} 个正在运行任务，会被一并停止。"
        box = QMessageBox(self)
        box.setWindowTitle("确认删除")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(text)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.button(QMessageBox.StandardButton.Yes).setText("删除")
        box.button(QMessageBox.StandardButton.No).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        remaining_ids: list[int] = []
        for account_id in ids:
            session = self._sessions.pop(account_id, None)
            if session is not None:
                self._stack.removeWidget(session.view)
                if self._schedule_owner is session:
                    self._clear_schedule()
                session.close()
            self._store.delete_account(account_id)
        self._account_list.clear_selection()
        self._undo_stack.clear()
        if self._active_account_id in ids:
            remaining = next(iter(self._sessions), None)
            self._active_account_id = remaining
            if remaining is not None:
                self._store.set_active_account_id(remaining)
                self._stack.setCurrentWidget(self._sessions[remaining].view)
            else:
                self._stack.setCurrentWidget(self._welcome)
        self._refresh_accounts()
        self._refresh_header()
        self._refresh_page_url()
        self._refresh_taskbar()
        self._refresh_session_count()
        self._show_toast(
            f"已删除 {len(ids)} 个账号" if len(ids) > 1 else "账号已删除"
        )

    def _copy_username(self) -> None:
        account_id = self._picked_account_id("复制")
        if account_id is None:
            return
        account = self._store.get_account(account_id)
        if account:
            self._copy_to_clipboard(account["username"])

    def _copy_password(self) -> None:
        account_id = self._picked_account_id("复制")
        if account_id is None:
            return
        try:
            password = self._store.get_password(account_id)
        except EncryptionError as exc:
            QMessageBox.critical(self, "错误", f"无法解密密码：{exc}")
            return
        self._copy_to_clipboard(password)

    def _copy_to_clipboard(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self._copied_text = text
        self._clipboard_timer.start(30000)

    def _forget_copy(self) -> None:
        self._clipboard_timer.stop()
        self._copied_text = None

    def _clear_clipboard(self) -> None:
        clipboard = QApplication.clipboard()
        expected = self._copied_text
        self._forget_copy()
        if expected is not None and clipboard.text() == expected:
            clipboard.clear()

    def _show_about(self) -> None:
        text = (
            f"<h3>{APP_NAME}</h3>"
            f"<p>版本：v{APP_VERSION}</p>"
            f"<p>开发者：{DEVELOPER}</p>"
            f"<p>邮箱：{EMAIL}</p>"
            f"<p>© 2026 {DEVELOPER} · 保留所有权利</p>"
        )
        QMessageBox.about(self, f"关于 {APP_NAME}", text)

    def _import_csv(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self, "选择要导入的 CSV 文件", "", "CSV 文件 (*.csv);;所有文件 (*.*)"
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
            try:
                content = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                content = raw.decode("gb18030")
            with io.StringIO(content, newline="") as handle:
                reader = csv.DictReader(handle, strict=True)
                required = {"nickname", "username", "password"}
                if not required.issubset(reader.fieldnames or []):
                    QMessageBox.critical(
                        self,
                        "格式错误",
                        "CSV 表头必须包含 nickname、username、password（notes 可选）。",
                    )
                    return
                if len(set(reader.fieldnames)) != len(reader.fieldnames):
                    raise ValueError("CSV 表头存在重复列")
                rows = []
                skipped = 0
                existing = {
                    str(item["username"]) for item in self._store.list_accounts()
                }
                for row in reader:
                    nickname = (row.get("nickname") or "").strip()
                    username = (row.get("username") or "").strip()
                    password = row.get("password") or ""
                    notes = (row.get("notes") or "").strip()
                    if None in row or not nickname or not username or not password:
                        raise ValueError(f"第 {reader.line_num} 行列数异常或缺少昵称、学号、密码")
                    if username in existing:
                        skipped += 1
                        continue
                    rows.append((nickname, username, password, notes))
                    existing.add(username)
            self._store.import_accounts(rows)
            imported = len(rows)
        except (OSError, ValueError, csv.Error, EncryptionError, sqlite3.Error) as exc:
            QMessageBox.critical(self, "导入失败", f"本次未导入任何账号。{exc}")
            return
        self._refresh_accounts()
        message = f"成功导入 {imported} 个账号。"
        if skipped:
            message += f"\n跳过 {skipped} 个重复学号。"
        QMessageBox.information(self, "导入完成", message)

    def _export_csv(self) -> None:
        path, _selected_filter = QFileDialog.getSaveFileName(
            self, "导出账号列表", "accounts.csv", "CSV 文件 (*.csv)"
        )
        if not path:
            return
        accounts = self._store.list_accounts()
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["nickname", "username", "notes"])
                for account in accounts:
                    writer.writerow(
                        [account["nickname"], account["username"], account["notes"]]
                    )
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        QMessageBox.information(
            self, "导出完成", f"已导出 {len(accounts)} 个账号（出于安全考虑不包含密码）。"
        )
