"""应用入口。"""

from __future__ import annotations

import os
from pathlib import Path

from .security import DpapiEncryptor
from .storage import AccountStore
from .ui.main_window import MainWindow


def default_db_path() -> Path:
    override = os.environ.get("JIAOWU_DB_PATH")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "data" / "accounts.db"


def main() -> None:
    store = AccountStore(default_db_path(), DpapiEncryptor())
    try:
        window = MainWindow(store)
        window.mainloop()
    finally:
        store.close()
