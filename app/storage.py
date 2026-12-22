"""账号数据的 SQLite 持久化存储。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class AccountStore:
    """账号存储，密码通过注入的加密器加密后再落盘。"""

    def __init__(self, db_path: str | Path, encryptor) -> None:
        self._encryptor = encryptor
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS course_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                entry TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS course_history_account ON course_history(account_id, id);

            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nickname TEXT NOT NULL,
                username TEXT NOT NULL,
                password_enc BLOB NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                last_used_at TEXT,
                sort_index INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sort_index INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self._migrate_sort_index()
        self._migrate_group_id()
        self._conn.commit()

    def _migrate_group_id(self) -> None:
        """老库补 group_id 列；没有分组的账号保持 NULL（界面上归「未分组」）。"""
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(accounts)").fetchall()
        }
        if "group_id" not in columns:
            self._conn.execute("ALTER TABLE accounts ADD COLUMN group_id INTEGER")

    def _migrate_sort_index(self) -> None:
        """老库补 sort_index 列，并按原有 id 顺序初始化，避免升级后顺序错乱。"""
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(accounts)").fetchall()
        }
        if "sort_index" not in columns:
            self._conn.execute(
                "ALTER TABLE accounts ADD COLUMN sort_index INTEGER NOT NULL DEFAULT 0"
            )
        self._conn.execute(
            "UPDATE accounts SET sort_index = id WHERE sort_index IS NULL OR sort_index = 0"
        )

    def add_account(
        self,
        nickname: str,
        username: str,
        password: str,
        notes: str = "",
        group_id: int | None = None,
    ) -> int:
        with self._conn:
            return self._insert_account(nickname, username, password, notes, group_id)

    def import_accounts(self, rows: list[tuple[str, str, str, str]]) -> None:
        """整批写入，任何一行加密或写入失败都回滚。"""
        with self._conn:
            for nickname, username, password, notes in rows:
                self._insert_account(nickname, username, password, notes, None)

    def _insert_account(self, nickname: str, username: str, password: str,
                        notes: str, group_id: int | None) -> int:
        encrypted = self._encryptor.encrypt(password.encode("utf-8"))
        # sort_index 只在同组内比较，新账号排到所属分组末尾
        if group_id is None:
            next_index = self._conn.execute(
                "SELECT COALESCE(MAX(sort_index), 0) + 1 FROM accounts"
                " WHERE group_id IS NULL"
            ).fetchone()[0]
        else:
            next_index = self._conn.execute(
                "SELECT COALESCE(MAX(sort_index), 0) + 1 FROM accounts"
                " WHERE group_id = ?",
                (group_id,),
            ).fetchone()[0]
        cursor = self._conn.execute(
            "INSERT INTO accounts "
            "(nickname, username, password_enc, notes, created_at, sort_index, group_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (nickname, username, encrypted, notes, _utcnow(), next_index, group_id),
        )
        return int(cursor.lastrowid)

    def reorder_accounts(self, ordered_ids: list[int]) -> None:
        """按给定 id 顺序重写 sort_index（只影响显示顺序，不动账号数据）。"""
        if not ordered_ids:
            return
        with self._conn:
            self._conn.executemany(
                "UPDATE accounts SET sort_index = ? WHERE id = ?",
                [(index + 1, account_id) for index, account_id in enumerate(ordered_ids)],
            )

    def update_account(
        self,
        account_id: int,
        *,
        nickname: str | None = None,
        username: str | None = None,
        password: str | None = None,
        notes: str | None = None,
    ) -> None:
        fields: dict[str, object] = {}
        if nickname is not None:
            fields["nickname"] = nickname
        if username is not None:
            fields["username"] = username
        if notes is not None:
            fields["notes"] = notes
        if password is not None:
            fields["password_enc"] = self._encryptor.encrypt(password.encode("utf-8"))
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields)
        self._conn.execute(
            f"UPDATE accounts SET {assignments} WHERE id = ?",
            (*fields.values(), account_id),
        )
        self._conn.commit()

    def delete_account(self, account_id: int) -> None:
        self._conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        if self._get_active_account_id() == account_id:
            self._conn.execute("DELETE FROM settings WHERE key = 'active_account_id'")
        self._conn.commit()

    _ACCOUNT_COLUMNS = (
        "a.id, a.nickname, a.username, a.notes, a.created_at, a.last_used_at,"
        " a.sort_index, a.group_id"
    )

    def list_accounts(self) -> list[dict]:
        """全量账号，按分组顺序排列，组内按 sort_index；未分组的排在最后。"""
        rows = self._conn.execute(
            f"SELECT {self._ACCOUNT_COLUMNS} FROM accounts a "
            "LEFT JOIN groups g ON a.group_id = g.id "
            "ORDER BY CASE WHEN a.group_id IS NULL THEN 1 ELSE 0 END,"
            " g.sort_index, a.sort_index, a.id"
        ).fetchall()
        return [dict(row) for row in rows]

    def list_accounts_in_group(self, group_id: int | None) -> list[dict]:
        if group_id is None:
            rows = self._conn.execute(
                f"SELECT {self._ACCOUNT_COLUMNS} FROM accounts a "
                "WHERE a.group_id IS NULL ORDER BY a.sort_index, a.id"
            ).fetchall()
        else:
            rows = self._conn.execute(
                f"SELECT {self._ACCOUNT_COLUMNS} FROM accounts a "
                "WHERE a.group_id = ? ORDER BY a.sort_index, a.id",
                (group_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ 分组
    def list_groups(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, name, sort_index FROM groups ORDER BY sort_index, id"
        ).fetchall()
        return [dict(row) for row in rows]

    def create_group(self, name: str) -> int:
        next_index = self._conn.execute(
            "SELECT COALESCE(MAX(sort_index), 0) + 1 FROM groups"
        ).fetchone()[0]
        cursor = self._conn.execute(
            "INSERT INTO groups (name, sort_index) VALUES (?, ?)",
            (name, next_index),
        )
        self._conn.commit()
        return int(cursor.lastrowid)

    def rename_group(self, group_id: int, name: str) -> None:
        self._conn.execute("UPDATE groups SET name = ? WHERE id = ?", (name, group_id))
        self._conn.commit()

    def delete_group(self, group_id: int) -> int:
        """删除分组，组内账号回到未分组；返回被移出的账号数。"""
        moved = self._conn.execute(
            "SELECT COUNT(*) FROM accounts WHERE group_id = ?", (group_id,)
        ).fetchone()[0]
        with self._conn:
            self._conn.execute(
                "UPDATE accounts SET group_id = NULL WHERE group_id = ?", (group_id,)
            )
            self._conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
        return int(moved)

    def reorder_groups(self, ordered_ids: list[int]) -> None:
        if not ordered_ids:
            return
        with self._conn:
            self._conn.executemany(
                "UPDATE groups SET sort_index = ? WHERE id = ?",
                [(index + 1, group_id) for index, group_id in enumerate(ordered_ids)],
            )

    def layout_snapshot(self) -> dict:
        """记录当前分组与排序，供「撤销」恢复。"""
        accounts = self._conn.execute(
            "SELECT id, group_id, sort_index FROM accounts"
        ).fetchall()
        groups = self._conn.execute(
            "SELECT id, sort_index FROM groups"
        ).fetchall()
        return {
            "accounts": [
                (int(row["id"]), row["group_id"], int(row["sort_index"]))
                for row in accounts
            ],
            "groups": [(int(row["id"]), int(row["sort_index"])) for row in groups],
        }

    def restore_layout(self, snapshot: dict) -> None:
        """恢复 layout_snapshot 的结果；指向已删除分组的账号回落到未分组。"""
        existing = {g["id"] for g in self.list_groups()}
        with self._conn:
            for account_id, group_id, sort_index in snapshot.get("accounts", []):
                target = group_id if group_id in existing else None
                self._conn.execute(
                    "UPDATE accounts SET group_id = ?, sort_index = ? WHERE id = ?",
                    (target, sort_index, account_id),
                )
            for group_id, sort_index in snapshot.get("groups", []):
                self._conn.execute(
                    "UPDATE groups SET sort_index = ? WHERE id = ?",
                    (sort_index, group_id),
                )

    def set_account_group(self, account_id: int, group_id: int | None) -> None:
        self._conn.execute(
            "UPDATE accounts SET group_id = ? WHERE id = ?", (group_id, account_id)
        )
        self._conn.commit()

    def get_account(self, account_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT id, nickname, username, notes, created_at, last_used_at,"
            " sort_index, group_id FROM accounts WHERE id = ?",
            (account_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_password(self, account_id: int) -> str:
        row = self._conn.execute(
            "SELECT password_enc FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"账号 {account_id} 不存在")
        return self._encryptor.decrypt(bytes(row["password_enc"])).decode("utf-8")

    def set_active_account_id(self, account_id: int | None) -> None:
        if account_id is None:
            self._conn.execute("DELETE FROM settings WHERE key = 'active_account_id'")
        else:
            if self.get_account(account_id) is None:
                raise KeyError(f"账号 {account_id} 不存在")
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES ('active_account_id', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(account_id),),
            )
            self._conn.execute(
                "UPDATE accounts SET last_used_at = ? WHERE id = ?",
                (_utcnow(), account_id),
            )
        self._conn.commit()

    def get_active_account_id(self) -> int | None:
        account_id = self._get_active_account_id()
        if account_id is not None and self.get_account(account_id) is None:
            self._conn.execute("DELETE FROM settings WHERE key = 'active_account_id'")
            self._conn.commit()
            return None
        return account_id

    def _get_active_account_id(self) -> int | None:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key = 'active_account_id'"
        ).fetchone()
        if row is None:
            return None
        try:
            return int(row["value"])
        except (TypeError, ValueError):
            return None

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._conn.commit()

    def course_history(self, account_id, limit=-1):
        return [row[0] for row in self._conn.execute(
            "SELECT entry FROM course_history WHERE account_id=? ORDER BY id DESC LIMIT ?",
            (account_id, limit))]

    def record_course(self, account_id, entry):
        with self._conn:
            self._conn.execute("INSERT INTO course_history(account_id, entry) VALUES (?, ?)",
                               (account_id, entry))

    def close(self) -> None:
        self._conn.close()
