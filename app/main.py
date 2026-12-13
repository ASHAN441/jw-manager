"""应用入口。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .runtime import prepare_chromium_flags

# 必须在导入 QtWebEngine 之前设置，否则后台会话会被 Chromium 节流。
prepare_chromium_flags()

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineCore import QWebEngineProfile
from PySide6.QtWidgets import QApplication

from .fonts import UI_FONT_QSS, install_fonts
from .meta import APP_NAME, APP_VERSION
from .security import DpapiEncryptor
from .storage import AccountStore
from .ui.main_window import MainWindow
from .web import standard_user_agent


STYLESHEET = (
    f'* {{ font-family: {UI_FONT_QSS}; color: #1f2329; }}\n'
    """
QMainWindow { background: #f5f6f8; }
QLineEdit, QComboBox {
    padding: 6px 8px;
    border: 1px solid #e6e8eb;
    border-radius: 6px;
    background: #ffffff;
    color: #1f2329;
}
QListWidget {
    border: 1px solid #e6e8eb;
    border-radius: 8px;
    background: #ffffff;
    color: #1f2329;
}
QListWidget::item { padding: 8px; border-radius: 6px; }
QListWidget::item:selected { background: #e9f7ef; color: #1f2329; }
QPushButton {
    padding: 7px 12px;
    border: 1px solid #e6e8eb;
    border-radius: 6px;
    background: #ffffff;
    color: #1f2329;
}
QPushButton:hover { background: #f3f4f6; }
QPushButton#primary {
    background: #2563eb;
    color: #ffffff;
    border: none;
    font-weight: 600;
    padding: 9px 12px;
}
QPushButton#export {
    background: #16a34a;
    color: #ffffff;
    border: none;
    font-weight: 600;
    padding: 9px 12px;
}
QPushButton#eval {
    background: #c2410c;
    color: #ffffff;
    border: none;
    font-weight: 600;
    padding: 9px 12px;
}
QPushButton#eval:hover { background: #9a3412; }
QPushButton#danger {
    background: #ffffff;
    color: #b91c1c;
    border: 1px solid #f0c6c6;
    font-weight: 600;
    padding: 9px 12px;
}
QPushButton#danger:hover { background: #fef2f2; border-color: #e0a3a3; }
QPushButton#danger:pressed { background: #fde8e8; }
QPushButton#danger:disabled {
    color: #9ca3af;
    border: 1px solid #d1d5db;
    background: #eef0f3;
}
QComboBox { padding: 6px 10px; }
QPushButton:disabled { color: #9ca3af; }
QFrame#sessionHeader { background: #ffffff; border-bottom: 1px solid #e6e8eb; }
QLabel#sessionName { font-size: 14px; font-weight: 600; }
QLabel#sessionUser { color: #6b7280; font-size: 10.5px; }
QLabel#sessionStatus {
    padding: 3px 8px;
    border-radius: 9px;
    background: #f3f4f6;
    color: #6b7280;
    font-size: 10px;
}
QLabel#sessionStatus[kind="online"] { background: #e9f7ef; color: #15803d; }
QLabel#sessionStatus[kind="running"] { background: #fff1e8; color: #c2410c; }
QLabel#sessionStatus[kind="logging"] { background: #e0ebff; color: #1d4ed8; }
QPushButton#linkButton {
    border: none;
    background: transparent;
    color: #2563eb;
    font-size: 10.5px;
    padding: 0;
}
QPushButton#linkButton:hover { color: #1d4ed8; }
QPushButton#linkButton:disabled { color: #9ca3af; }
QPushButton#closeSession { font-size: 10.5px; padding: 2px 8px; }
QFrame#taskBar { background: #ffffff; border-top: 1px solid #e6e8eb; }
QFrame#taskRow { background: #fafbfc; border: 1px solid #eef0f3; border-radius: 6px; }
QLabel#taskTitle { font-size: 11.5px; font-weight: 600; }
QLabel#taskMeta { color: #6b7280; font-size: 10.5px; }
QPushButton#taskName {
    border: none;
    background: transparent;
    text-align: left;
    padding: 0;
    font-size: 11px;
    font-weight: 600;
    color: #1f2329;
}
QPushButton#taskName:hover { color: #2563eb; }
QPushButton#stopTask {
    border: none;
    background: transparent;
    color: #c2410c;
    font-size: 10.5px;
    padding: 0 4px;
}
QPushButton#stopTask:hover { color: #9a3412; }
QProgressBar#taskProgress {
    border: none;
    background: #eef0f3;
    border-radius: 3px;
}
QProgressBar#taskProgress::chunk { background: #f59e0b; border-radius: 3px; }
QProgressBar#taskProgress[kind="export"]::chunk { background: #16a34a; }
"""
)


def default_db_path() -> Path:
    override = os.environ.get("JIAOWU_DB_PATH")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "data" / "accounts.db"


def icon_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app.ico"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent / "app.ico"


def _asset_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent / "assets"


def _setup_fonts(app: QApplication) -> None:
    # 字体族与回退顺序集中在 app/fonts.py，界面各处只引用同一条声明。
    install_fonts(app, _asset_dir())


def main() -> None:
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    profile = QWebEngineProfile.defaultProfile()
    profile.setHttpUserAgent(standard_user_agent(profile.httpUserAgent()))
    app.setStyle("Fusion")
    _setup_fonts(app)
    app.setStyleSheet(STYLESHEET)
    icon = icon_path()
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    store = AccountStore(default_db_path(), DpapiEncryptor())
    window = MainWindow(store)
    window.show()
    try:
        exit_code = app.exec()
    finally:
        store.close()
    sys.exit(exit_code)
