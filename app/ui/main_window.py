"""教务系统管理器的主窗口。"""

from __future__ import annotations

import csv
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ..browser import (
    DEFAULT_LOGIN_URL,
    SYSTEM_URLS,
    BrowserSession,
    open_and_login,
)
from ..security import EncryptionError
from ..storage import AccountStore


class AccountDialog(tk.Toplevel):
    """用于新增或编辑账号的模态对话框。"""

    def __init__(self, parent, title: str, initial: dict | None = None) -> None:
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.result: dict | None = None

        initial = initial or {}
        self._nickname = tk.StringVar(value=initial.get("nickname", ""))
        self._username = tk.StringVar(value=initial.get("username", ""))
        self._password = tk.StringVar(value=initial.get("password", ""))
        self._notes = tk.StringVar(value=initial.get("notes", ""))

        frame = ttk.Frame(self, padding=12)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)

        fields = [
            ("昵称", self._nickname, False),
            ("用户名", self._username, False),
            ("密码", self._password, True),
            ("备注", self._notes, False),
        ]
        self._entries: list[ttk.Entry] = []
        for row_index, (label, variable, is_password) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=row_index, column=0, sticky="w", pady=4)
            entry = ttk.Entry(
                frame,
                textvariable=variable,
                width=32,
                show="*" if is_password else "",
            )
            entry.grid(row=row_index, column=1, sticky="we", pady=4)
            self._entries.append(entry)

        buttons = ttk.Frame(frame)
        buttons.grid(row=len(fields), column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="确定", command=self._submit).pack(side="right", padx=(0, 6))

        self.bind("<Return>", lambda _event: self._submit())
        self.bind("<Escape>", lambda _event: self.destroy())

        self.transient(parent)
        self.wait_visibility()
        self.grab_set()
        self._entries[0].focus_set()
        self.wait_window()

    def _submit(self) -> None:
        nickname = self._nickname.get().strip()
        username = self._username.get().strip()
        password = self._password.get()
        if not nickname or not username or not password:
            messagebox.showwarning("提示", "昵称、用户名和密码不能为空", parent=self)
            return
        self.result = {
            "nickname": nickname,
            "username": username,
            "password": password,
            "notes": self._notes.get().strip(),
        }
        self.destroy()


class MainWindow(tk.Tk):
    def __init__(self, store: AccountStore) -> None:
        super().__init__()
        self._store = store
        self._clipboard_clear_job: str | None = None
        self._login_queue: queue.Queue = queue.Queue()
        self._sessions: list[BrowserSession] = []
        self._login_busy = False

        self.title("教务系统管理器")
        self.geometry("860x580")
        self.minsize(720, 480)

        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_args: self._refresh())
        self._status_var = tk.StringVar(value="当前账号：无")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build_ui()
        self._refresh()

    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=(10, 10, 10, 0))
        top.pack(fill="x")
        ttk.Label(top, text="系统地址").pack(side="left")
        self._url_var = tk.StringVar(value=self._load_url())
        self._url_combo = ttk.Combobox(
            top,
            textvariable=self._url_var,
            values=[url for _label, url in SYSTEM_URLS],
            width=48,
        )
        self._url_combo.pack(side="left", padx=(6, 6), fill="x", expand=True)
        self._url_combo.bind("<<ComboboxSelected>>", lambda _event: self._save_url())
        self._url_combo.bind("<FocusOut>", lambda _event: self._save_url())
        self._login_button = ttk.Button(top, text="打开并登录", command=self._open_and_login)
        self._login_button.pack(side="left", padx=(6, 2))
        ttk.Button(top, text="关闭浏览器", command=self._close_browsers).pack(side="left", padx=2)

        search_bar = ttk.Frame(self, padding=(10, 8, 10, 4))
        search_bar.pack(fill="x")
        ttk.Label(search_bar, text="搜索").pack(side="left")
        search = ttk.Entry(search_bar, textvariable=self._search_var)
        search.pack(side="left", padx=(6, 0), fill="x", expand=True)
        search.focus_set()

        actions = ttk.Frame(self, padding=(10, 0, 10, 4))
        actions.pack(fill="x")
        for text, command in [
            ("添加", self._add_account),
            ("编辑", self._edit_account),
            ("删除", self._delete_account),
            ("设为当前", self._set_active),
            ("复制用户名", self._copy_username),
            ("复制密码", self._copy_password),
            ("导入 CSV", self._import_csv),
            ("导出 CSV", self._export_csv),
        ]:
            ttk.Button(actions, text=text, command=command).pack(side="left", padx=(0, 6))

        list_frame = ttk.Frame(self, padding=(10, 0, 10, 6))
        list_frame.pack(fill="both", expand=True)

        columns = ("nickname", "username", "active", "notes")
        self._tree = ttk.Treeview(
            list_frame, columns=columns, show="headings", selectmode="browse"
        )
        self._tree.heading("nickname", text="昵称")
        self._tree.heading("username", text="用户名")
        self._tree.heading("active", text="当前")
        self._tree.heading("notes", text="备注")
        self._tree.column("nickname", width=160, anchor="w")
        self._tree.column("username", width=180, anchor="w")
        self._tree.column("active", width=60, anchor="center")
        self._tree.column("notes", width=280, anchor="w")
        self._tree.tag_configure("active", background="#d9f2e6")

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._tree.bind("<Double-1>", lambda _event: self._set_active())
        self._tree.bind("<Return>", lambda _event: self._set_active())

        status = ttk.Frame(self, padding=(10, 6))
        status.pack(fill="x")
        ttk.Label(status, textvariable=self._status_var).pack(side="left")

    def _refresh(self) -> None:
        query = self._search_var.get().strip().lower()
        accounts = self._store.list_accounts()
        active_id = self._store.get_active_account_id()

        self._tree.delete(*self._tree.get_children())
        for account in accounts:
            searchable = (
                f"{account['nickname']} {account['username']} {account['notes']}"
            ).lower()
            if query and query not in searchable:
                continue
            is_active = account["id"] == active_id
            self._tree.insert(
                "",
                "end",
                iid=str(account["id"]),
                values=(
                    account["nickname"],
                    account["username"],
                    "★" if is_active else "",
                    account["notes"],
                ),
                tags=("active",) if is_active else (),
            )

        active = next((account for account in accounts if account["id"] == active_id), None)
        if active:
            self._status_var.set(
                f"当前账号：{active['nickname']}（{active['username']}）"
            )
        else:
            self._status_var.set("当前账号：无")

    def _selected_account_id(self) -> int | None:
        selection = self._tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先在列表中选择一个账号")
            return None
        return int(selection[0])

    def _load_url(self) -> str:
        saved = self._store.get_setting("login_url")
        if saved:
            return saved
        self._store.set_setting("login_url", DEFAULT_LOGIN_URL)
        return DEFAULT_LOGIN_URL

    def _save_url(self) -> None:
        self._store.set_setting("login_url", self._url_var.get().strip() or DEFAULT_LOGIN_URL)

    def _open_and_login(self) -> None:
        if self._login_busy:
            return
        account_id = self._selected_account_id()
        if account_id is None:
            return
        account = self._store.get_account(account_id)
        if account is None:
            return
        try:
            password = self._store.get_password(account_id)
        except EncryptionError as exc:
            messagebox.showerror("错误", f"无法解密密码：{exc}")
            return
        url = self._url_var.get().strip() or DEFAULT_LOGIN_URL
        self._save_url()
        self._store.set_active_account_id(account_id)
        self._refresh()
        self._set_login_busy(True)
        threading.Thread(
            target=self._login_worker,
            args=(url, account["username"], password),
            daemon=True,
        ).start()
        self.after(150, self._poll_login_results)

    def _login_worker(self, url: str, username: str, password: str) -> None:
        try:
            session = open_and_login(url, username, password)
            self._login_queue.put(("ok", session, ""))
        except Exception as exc:  # noqa: BLE001
            self._login_queue.put(("error", None, str(exc)))

    def _poll_login_results(self) -> None:
        try:
            kind, session, message = self._login_queue.get_nowait()
        except queue.Empty:
            self.after(150, self._poll_login_results)
            return

        self._set_login_busy(False)
        if kind == "ok" and session is not None:
            self._sessions.append(session)
            self._status_var.set("登录成功，请在浏览器中继续操作")
            messagebox.showinfo("登录成功", "已打开教务系统并完成登录。")
        else:
            self._status_var.set("登录失败")
            messagebox.showerror("登录失败", message or "未知错误")

    def _set_login_busy(self, busy: bool) -> None:
        self._login_busy = busy
        self._login_button.configure(state="disabled" if busy else "normal")

    def _close_browsers(self) -> None:
        for session in self._sessions:
            session.close()
        self._sessions.clear()
        self._status_var.set("已关闭所有浏览器窗口")

    def _on_close(self) -> None:
        self._close_browsers()
        self.destroy()

    def _add_account(self) -> None:
        dialog = AccountDialog(self, "添加账号")
        if dialog.result:
            self._store.add_account(**dialog.result)
            self._refresh()

    def _edit_account(self) -> None:
        account_id = self._selected_account_id()
        if account_id is None:
            return
        account = self._store.get_account(account_id)
        if account is None:
            self._refresh()
            return
        try:
            password = self._store.get_password(account_id)
        except EncryptionError as exc:
            messagebox.showerror("错误", f"无法解密密码：{exc}")
            return
        dialog = AccountDialog(self, "编辑账号", initial={**account, "password": password})
        if dialog.result:
            self._store.update_account(account_id, **dialog.result)
            self._refresh()

    def _delete_account(self) -> None:
        account_id = self._selected_account_id()
        if account_id is None:
            return
        if not messagebox.askyesno("确认删除", "确定要删除该账号吗？此操作不可撤销。"):
            return
        self._store.delete_account(account_id)
        self._refresh()

    def _set_active(self) -> None:
        account_id = self._selected_account_id()
        if account_id is None:
            return
        self._store.set_active_account_id(account_id)
        self._refresh()

    def _copy_username(self) -> None:
        account_id = self._selected_account_id()
        if account_id is None:
            return
        account = self._store.get_account(account_id)
        if account:
            self._copy_to_clipboard(account["username"])

    def _copy_password(self) -> None:
        account_id = self._selected_account_id()
        if account_id is None:
            return
        try:
            password = self._store.get_password(account_id)
        except EncryptionError as exc:
            messagebox.showerror("错误", f"无法解密密码：{exc}")
            return
        self._copy_to_clipboard(password)

    def _copy_to_clipboard(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        if self._clipboard_clear_job is not None:
            self.after_cancel(self._clipboard_clear_job)
        self._clipboard_clear_job = self.after(30_000, self._clear_clipboard)

    def _clear_clipboard(self) -> None:
        self.clipboard_clear()
        self._clipboard_clear_job = None

    def _import_csv(self) -> None:
        path = filedialog.askopenfilename(
            title="选择要导入的 CSV 文件",
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                required = {"nickname", "username", "password"}
                if not required.issubset(reader.fieldnames or []):
                    messagebox.showerror(
                        "格式错误",
                        "CSV 表头必须包含 nickname、username、password（notes 可选）。",
                    )
                    return
                imported = 0
                for row in reader:
                    nickname = (row.get("nickname") or "").strip()
                    username = (row.get("username") or "").strip()
                    password = row.get("password") or ""
                    notes = (row.get("notes") or "").strip()
                    if not nickname or not username or not password:
                        continue
                    self._store.add_account(nickname, username, password, notes)
                    imported += 1
        except OSError as exc:
            messagebox.showerror("导入失败", str(exc))
            return
        self._refresh()
        messagebox.showinfo("导入完成", f"成功导入 {imported} 个账号。")

    def _export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            title="导出账号列表",
            defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv")],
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
            messagebox.showerror("导出失败", str(exc))
            return
        messagebox.showinfo(
            "导出完成", f"已导出 {len(accounts)} 个账号（出于安全考虑不包含密码）。"
        )
