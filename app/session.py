"""单个账号的独立浏览器会话。

每个账号持有自己的 QWebEngineProfile / QWebEngineView / QWebEnginePage，
Cookie、LocalStorage 和页面状态互不影响；登录、导出课表、评教都在会话内完成。
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import QFileDialog, QInputDialog
from PySide6.QtWebEngineCore import (
    QWebEngineDownloadRequest,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from .eval import (
    build_injection_script,
    eval_diagnostics_script,
    page_probe_script,
    write_eval_diagnostics,
)
from .course import CourseTask
from .meta import APP_NAME
from .web import (
    DEFAULT_LOGIN_URL,
    SYSTEM_URLS,
    evaluation_url,
    is_login_page_url,
    standard_user_agent,
    timetable_url,
)

STATE_OFFLINE = "offline"
STATE_LOGGING = "logging"
STATE_ONLINE = "online"
STATE_EXPORTING = "exporting"
STATE_EVALUATING = "evaluating"

EVAL_POLL_INTERVAL_MS = 700
EVAL_POLL_MAX_ATTEMPTS = 15
EVAL_STATUS_POLL_MS = 1000


def account_initial(name: str) -> str:
    """账号头像文字：数字学号取后两位，其余取首字。"""
    text = (name or "?").strip()
    if not text:
        return "?"
    return text[-2:] if text[0].isdigit() else text[0]


def trusted_login_url(url: QUrl) -> bool:
    target = QUrl(url)
    target.setQuery(None)
    target.setFragment(None)
    return any(target == QUrl(preset) for _, preset in SYSTEM_URLS)


def build_login_script(username: str, password: str, captcha: str | None) -> str:
    """构造自动登录脚本，使用登录页自带的 RSA 公钥加密密码。"""
    allowed = json.dumps([url for _, url in SYSTEM_URLS])
    captcha_js = "null" if captcha is None else json.dumps(captcha)
    return (
        "(function(){"
        f"if(!{allowed}.includes(location.origin+location.pathname))return 'untrusted';"
        "var u=document.getElementById('yhm'),p=document.getElementById('mm');"
        "if(!u||!p){return 'fields-missing';}"
        "var f=u.form;if(!f)return 'no-form';"
        "if(new URL(f.action).origin!==location.origin)return 'untrusted';"
        f"u.value={json.dumps(username)};"
        "fetch(location.origin+'/jwglxt/xtgl/login_getPublicKey.html?time='+Date.now(),"
        "{redirect:'error'})"
        ".then(function(r){return r.json();})"
        ".then(function(key){"
        "var rsa=new RSAKey();"
        "rsa.setPublic(b64tohex(key.modulus),b64tohex(key.exponent));"
        f"var enc=hex2b64(rsa.encrypt({json.dumps(password)}));"
        "p.value=enc;"
        "var h=document.getElementById('hidMm');if(h){h.value=enc;}"
        f"var y=document.getElementById('yzm');if(y&&{captcha_js}!==null){{y.value={captcha_js};}}"
        "if(new URL(f.action).origin===location.origin){f.submit();return 'submitted';}"
        "return 'no-form';"
        "})"
        ".catch(function(e){console.log('login-err',e.message);});"
        "return 'started';"
        "})()"
    )


def _open_links_in_place_script() -> QWebEngineScript:
    script = QWebEngineScript()
    script.setName("open-links-in-place")
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(True)
    script.setSourceCode(
        "(function(){"
        "document.addEventListener('click',function(e){"
        "var el=e.target;"
        "while(el&&el!==document){"
        "if(el.tagName&&el.tagName.toLowerCase()==='a'&&el.getAttribute('target')==='_blank'){"
        "el.setAttribute('target','_self');break;}"
        "el=el.parentNode;"
        "}"
        "},true);"
        "})();"
    )
    return script


class SessionPage(QWebEnginePage):
    """会话页面：拦截 JS 弹窗和新建窗口。"""

    alert_received = Signal(str)
    popup_requested = Signal(object)

    def javaScriptAlert(self, security_origin: QUrl, msg: str) -> None:  # noqa: N802
        self.alert_received.emit(msg)

    def createWindow(self, _window_type) -> QWebEnginePage:  # noqa: N802
        view = QWebEngineView()
        view.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        page = SessionPage(self.profile(), view)
        view.setPage(page)
        self.popup_requested.emit(view)
        return page


class AccountSession(QObject):
    """一个账号的独立会话及任务状态机。"""

    state_changed = Signal(int)
    login_succeeded = Signal(int)
    login_failed = Signal(int, str)
    task_finished = Signal(int, str, bool)
    task_status_changed = Signal(int, str)
    error = Signal(int, str, str)
    pdf_saved = Signal(int, str)

    def __init__(
        self,
        account_id: int,
        nickname: str,
        username: str,
        base_url: str = DEFAULT_LOGIN_URL,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.account_id = account_id
        self.nickname = nickname
        self.username = username
        self.base_url = (base_url or DEFAULT_LOGIN_URL).strip() or DEFAULT_LOGIN_URL

        self.state = STATE_OFFLINE
        self.task: str | None = None
        self.detail = "未登录"
        self.logged_in = False
        self.quiet = False

        self._attempt = 0
        self._pending_login: tuple[str, str] | None = None
        self._login_in_progress = False
        self._login_after: str | None = None
        self._export_state: str | None = None
        self._export_popup: QWebEngineView | None = None
        self._download: QWebEngineDownloadRequest | None = None
        self._eval_state: str | None = None
        self._eval_attempts = 0
        self._eval_auto_start = True
        self._popups: list[QWebEngineView] = []

        self.profile = QWebEngineProfile(self)
        self.profile.setHttpUserAgent(standard_user_agent(self.profile.httpUserAgent()))

        self.view = QWebEngineView()
        self.page = SessionPage(self.profile, self.view)
        self.view.setPage(self.page)
        self.page.scripts().insert(_open_links_in_place_script())

        self.view.loadFinished.connect(self._on_load_finished)
        self.view.urlChanged.connect(self._on_url_changed)
        self.page.alert_received.connect(self._on_alert)
        self.page.popup_requested.connect(self._on_popup)
        self.profile.downloadRequested.connect(self._on_download_requested)

        self.course = CourseTask(self)
        self.swap_job = None
        self._login_timeout = QTimer(self)
        self._login_timeout.setSingleShot(True)
        self._login_timeout.timeout.connect(self._on_login_timeout)

        self._login_poll = QTimer(self)
        self._login_poll.setInterval(500)
        self._login_poll.timeout.connect(self._poll_login_result)

        self._eval_timer = QTimer(self)
        self._eval_timer.setInterval(EVAL_POLL_INTERVAL_MS)
        self._eval_timer.timeout.connect(self._poll_eval_page)

        self._eval_guard = QTimer(self)
        self._eval_guard.setSingleShot(True)
        self._eval_guard.timeout.connect(self._reset_eval_guard)

        self._eval_status_timer = QTimer(self)
        self._eval_status_timer.setInterval(EVAL_STATUS_POLL_MS)
        self._eval_status_timer.timeout.connect(self._poll_eval_status)

    # ------------------------------------------------------------------ 状态
    @property
    def is_busy(self) -> bool:
        return self.task is not None

    def status_text(self) -> str:
        if self.task == "换课":
            return "换课中"
        if self.task == "选课":
            return "已暂停" if self.course.status == "已暂停" else "选课中"
        if self.state == STATE_ONLINE and getattr(self, "course", None) and self.course.status == "已选上":
            return "已选上"
        if self.state == STATE_EVALUATING:
            return "评教中"
        if self.state == STATE_EXPORTING:
            return "导出中"
        if self.state == STATE_LOGGING:
            return "登录中"
        if self.state == STATE_ONLINE:
            return "已登录"
        return "未登录"

    def status_kind(self) -> str:
        if self.state in (STATE_EVALUATING, STATE_EXPORTING, "course", "swap"):
            return "running"
        if self.state == STATE_LOGGING:
            return "logging"
        if self.state == STATE_ONLINE:
            return "online"
        return "offline"

    def _emit_state(self, state: str, detail: str | None = None) -> None:
        self.state = state
        if detail is not None:
            self.detail = detail
        self.state_changed.emit(self.account_id)

    def _set_detail(self, detail: str) -> None:
        self.detail = detail
        self.task_status_changed.emit(self.account_id, detail)

    def update_identity(self, nickname: str, username: str) -> None:
        self.nickname = nickname
        self.username = username
        self.state_changed.emit(self.account_id)

    # ------------------------------------------------------------------ 登录
    def load_login_page(self, base_url: str | None = None) -> None:
        if base_url:
            self.base_url = base_url.strip() or DEFAULT_LOGIN_URL
        if self._login_in_progress:
            return
        self.logged_in = False
        self._emit_state(STATE_OFFLINE, "未登录")
        self.view.load(QUrl(self.base_url))

    def begin_login(
        self,
        username: str,
        password: str,
        base_url: str | None = None,
        after: str | None = None,
    ) -> bool:
        if self._login_in_progress or self.is_busy:
            return False
        if base_url:
            self.base_url = base_url.strip() or DEFAULT_LOGIN_URL
        self.username = username
        self._attempt += 1
        self._pending_login = (username, password)
        self._login_in_progress = True
        self._login_after = after
        self.logged_in = False
        self._emit_state(STATE_LOGGING, "正在登录…")
        self._login_poll.stop()
        self.profile.cookieStore().deleteAllCookies()
        self.view.load(QUrl(self.base_url))
        self._login_timeout.start(30000)
        return True

    def _during_login(self, callback):
        attempt = self._attempt

        def guarded(result):
            if self._login_in_progress and attempt == self._attempt:
                callback(result)

        return guarded

    def _on_load_finished(self, ok: bool) -> None:
        if self._pending_login is not None:
            if not ok:
                self._login_failed("页面加载失败，请检查系统地址和网络")
                return
            if not trusted_login_url(QUrl(self.base_url)) or not trusted_login_url(self.view.url()):
                self._login_failed("仅允许在两个预设内网登录页自动填写账号密码")
                return
            username, password = self._pending_login
            self._pending_login = None
            probe = (
                "(function(){var d=document.getElementById('yzmDiv');"
                "return !!(d && (d.offsetWidth>0||d.offsetHeight>0));})()"
            )
            self.page.runJavaScript(
                probe,
                self._during_login(
                    lambda need: self._after_captcha_probe(bool(need), username, password)
                ),
            )
            return

        if self._login_in_progress:
            if not ok:
                self._login_failed("登录跳转页面加载失败")
            else:
                self._poll_login_result()
            return

        if self._export_state == "loading_timetable":
            if not ok:
                self._fail_export("课表页面加载失败，请检查网络")
                return
            if is_login_page_url(self.view.url().toString()):
                self._fail_export("登录状态已失效，请重新登录")
                return
            self._export_state = "exporting"
            self._set_detail("正在导出课表 PDF…")
            QTimer.singleShot(1500, self._trigger_export_click)

    def _after_captcha_probe(
        self, need_captcha: bool, username: str, password: str
    ) -> None:
        captcha: str | None = None
        if need_captcha:
            attempt = self._attempt
            text, accepted = QInputDialog.getText(
                self.view,
                "需要验证码",
                "系统要求输入验证码，请查看右侧浏览器中的验证码图片后输入：",
            )
            if not self._login_in_progress or attempt != self._attempt:
                return
            if not accepted or not text.strip():
                self._login_failed("已取消登录（需要验证码）")
                return
            captcha = text.strip()
        if not trusted_login_url(self.view.url()):
            self._login_failed("登录页面已更改，已停止自动填写")
            return
        self.page.runJavaScript(
            build_login_script(username, password, captcha),
            self._during_login(self._on_login_injected),
        )
        self._login_poll.start()

    def _on_login_injected(self, result: object) -> None:
        if result == "untrusted":
            self._login_failed("登录页或表单地址不受信任")
        elif result in ("fields-missing", "no-form"):
            self._login_failed("登录页结构异常，请确认系统地址是否正确")

    def _on_url_changed(self, url: QUrl) -> None:
        text = url.toString()
        if (
            not self._login_in_progress
            and self.logged_in
            and is_login_page_url(text)
        ):
            self.logged_in = False
            if self.task == "换课":
                self.stop_task()
            if self.task == "选课":
                self.course.finish("登录已失效")
            self._emit_state(STATE_OFFLINE, "登录已失效")

    def _on_alert(self, message: str) -> None:
        if self._login_in_progress:
            self._login_failed(message or "登录失败，请检查用户名或密码")

    def _on_login_timeout(self) -> None:
        if self._login_in_progress:
            self._login_failed("登录超时，请检查网络或账号密码")

    def _poll_login_result(self) -> None:
        if not self._login_in_progress:
            self._login_poll.stop()
            return
        current = self.view.url()
        if not is_login_page_url(current.toString()):
            home = QUrl(self.base_url).resolved(QUrl("index_initMenu.html"))
            target = QUrl(current)
            target.setQuery(None)
            target.setFragment(None)
            if target != home:
                return
            self.page.runJavaScript(
                """document.readyState === 'complete' && !document.querySelector('#mm') &&
                !!document.querySelector("a[href*='login_logout'], [onclick*='logout'], #cdNav, #navbar-tabs, .navbar-nav a[href*='gnmkdm']")""",
                self._during_login(lambda verified: self._confirm_home(current, verified)),
            )
            return
        script = (
            "(document.getElementById('tips')"
            "?(document.getElementById('tips').innerText||'').trim():'')"
        )
        self.page.runJavaScript(script, self._during_login(self._on_tips_result))

    def _confirm_home(self, expected: QUrl, verified: object) -> None:
        if self._login_in_progress and verified is True and self.view.url() == expected:
            self._login_success()

    def _on_tips_result(self, text: object) -> None:
        if not self._login_in_progress:
            return
        message = str(text or "").strip()
        if message:
            self._login_failed(message)

    def _login_success(self) -> None:
        self._login_in_progress = False
        self._login_timeout.stop()
        self._login_poll.stop()
        self.logged_in = True
        self._emit_state(STATE_ONLINE, "已登录")
        self.login_succeeded.emit(self.account_id)
        action = self._login_after
        self._login_after = None
        if action == "evaluation":
            attempt = self._attempt
            QTimer.singleShot(100, lambda: self.logged_in and attempt == self._attempt
                              and self.start_evaluation(auto_start=True))

    def _login_failed(self, message: str) -> None:
        self._login_in_progress = False
        self._login_after = None
        self._pending_login = None
        self._login_timeout.stop()
        self._login_poll.stop()
        self.logged_in = False
        self._emit_state(STATE_OFFLINE, "登录失败")
        self.login_failed.emit(self.account_id, message)

    # ------------------------------------------------------------------ 导出课表
    def start_timetable_export(self, base_url: str | None = None) -> bool:
        if not self.logged_in:
            self.error.emit(self.account_id, "提示", "请先登录该账号后再导出课表")
            return False
        if self.is_busy:
            self.error.emit(
                self.account_id, "提示", f"该账号正在运行「{self.task}」，请先停止"
            )
            return False
        if base_url:
            self.base_url = base_url.strip() or DEFAULT_LOGIN_URL
        self._ensure_active_page()
        self.task = "导出课表"
        self._export_state = "loading_timetable"
        self._emit_state(STATE_EXPORTING, "正在打开课表页…")
        self.view.load(QUrl(timetable_url(self.base_url)))
        return True

    def _trigger_export_click(self) -> None:
        script = (
            "(function(){var b=document.getElementById('shcPDF');"
            "if(b){b.click();return 'clicked';}return 'no-button';})()"
        )
        self.page.runJavaScript(script, self._on_export_clicked)

    def _on_export_clicked(self, result: object) -> None:
        if result == "no-button":
            self._fail_export("未找到导出 PDF 按钮")
            return
        self._set_detail("等待 PDF 下载…")

    def _on_download_requested(self, download: QWebEngineDownloadRequest) -> None:
        if self.task != "导出课表":
            download.cancel()
            return
        suggested = download.suggestedFileName() or "课表.pdf"
        initial_path = str(Path.home() / "Downloads" / suggested)
        chosen, _selected = QFileDialog.getSaveFileName(
            self.view, f"保存课表 PDF - {self.nickname}", initial_path, "PDF 文件 (*.pdf)"
        )
        if not chosen:
            download.cancel()
            self._fail_export("已取消保存")
            return
        if not chosen.lower().endswith(".pdf"):
            chosen += ".pdf"
        target = Path(chosen)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._download = download
        download.setDownloadDirectory(str(target.parent))
        download.setDownloadFileName(target.name)
        download.accept()
        self._set_detail("PDF 下载中…")
        download.isFinishedChanged.connect(
            lambda d=download, p=str(target): self._on_download_finished(d, p)
        )

    def _on_download_finished(
        self, download: QWebEngineDownloadRequest, path: str
    ) -> None:
        self._download = None
        self._close_export_popup()
        self._export_state = None
        if download.state() == QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
            self._finish_task("导出课表", True)
            self._set_detail("课表已保存")
            self.pdf_saved.emit(self.account_id, path)
        else:
            self._finish_task("导出课表", False)
            self._set_detail("下载未完成")
            self.error.emit(self.account_id, "下载未完成", "PDF 下载未完成，请重试")

    def _fail_export(self, message: str) -> None:
        self._export_state = None
        self._close_export_popup()
        self._finish_task("导出课表", False)
        self._set_detail("导出失败")
        self.error.emit(self.account_id, "导出课表", message)

    def _close_export_popup(self) -> None:
        if self._export_popup is not None:
            try:
                self._export_popup.close()
            except Exception:  # noqa: BLE001
                pass
            self._export_popup = None

    # ------------------------------------------------------------------ 评教
    def start_evaluation(
        self,
        auto_start: bool = True,
        quiet: bool = False,
        base_url: str | None = None,
    ) -> bool:
        if not self.logged_in:
            self.error.emit(self.account_id, "评教助手", "请先登录该账号后再评教")
            return False
        if self.is_busy:
            self.error.emit(
                self.account_id, "评教助手", f"该账号正在运行「{self.task}」，请先停止"
            )
            return False
        if base_url:
            self.base_url = base_url.strip() or DEFAULT_LOGIN_URL
        self._ensure_active_page()
        self.quiet = quiet
        self._eval_auto_start = auto_start
        self._eval_state = "waiting"
        self._eval_attempts = 0
        self.task = "评教"
        self._emit_state(STATE_EVALUATING, "正在打开评教页…")
        self.view.load(QUrl(evaluation_url(self.base_url)))
        self._eval_timer.start()
        return True

    def keep_alive(self) -> None:
        """公开的保活入口：后台任务的会话切到幕后时也要保持 Active。"""
        self._ensure_active_page()

    def _ensure_active_page(self) -> None:
        """避免隐藏会话被 QtWebEngine 冻结，保证后台任务继续执行。

        QStackedWidget 把非当前会话隐藏后，QtWebEngine 可能把页面标记为
        Inactive/Frozen，页面里的评教脚本就会停住——看起来像「只有当前账号在跑」。
        因此任务进行中每次轮询、以及切换账号时都要重新置为 Active。
        """
        if not self.task:
            return
        try:
            self.page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
        except (AttributeError, RuntimeError):
            pass

    def _poll_eval_page(self) -> None:
        self._ensure_active_page()
        if self._eval_state != "waiting":
            if self._eval_state is None:
                self._eval_timer.stop()
            return
        if self._login_in_progress:
            return
        if is_login_page_url(self.view.url().toString()):
            self._eval_timer.stop()
            self._capture_eval_diagnostics("login-redirect")
            self._abort_eval("登录状态已失效，请重新登录后再评教")
            return
        if self._eval_attempts >= EVAL_POLL_MAX_ATTEMPTS:
            self._eval_timer.stop()
            self._capture_eval_diagnostics("timeout")
            self._abort_eval("评教页面加载超时，请检查网络或系统入口")
            return
        self._eval_attempts += 1
        self._eval_state = "probing"
        self._eval_guard.start(5000)
        self.page.runJavaScript(page_probe_script(), self._on_eval_page_probed)

    def _on_eval_page_probed(self, result: object) -> None:
        self._eval_guard.stop()
        if self._eval_state != "probing":
            return
        if result == "denied":
            self._eval_timer.stop()
            self._capture_eval_diagnostics("denied")
            self._abort_eval("教务系统拒绝访问评教内容（没有访问权限）")
            return
        if result == "ok-denied":
            self._capture_eval_diagnostics("denied-with-list")
        elif result != "ok":
            self._eval_state = "waiting"
            return
        try:
            script = build_injection_script()
        except OSError as exc:
            self._abort_eval(f"读取评教脚本失败：{exc}")
            return
        self._eval_timer.stop()
        self._eval_state = "injecting"
        self._eval_guard.start(5000)
        self.page.runJavaScript(script, self._on_eval_injected)

    def _abort_eval(self, message: str) -> None:
        self._eval_timer.stop()
        self._eval_guard.stop()
        self._eval_status_timer.stop()
        self._eval_state = None
        self._eval_attempts = 0
        was_task = self.task == "评教"
        self.task = None
        self.quiet = False
        self._emit_state(STATE_ONLINE, "评教失败")
        self.error.emit(self.account_id, "评教助手", message)
        if was_task:
            self.task_finished.emit(self.account_id, "评教", False)

    def _capture_eval_diagnostics(self, reason: str) -> None:
        def done(payload: object) -> None:
            try:
                write_eval_diagnostics(
                    str(payload or ""),
                    reason,
                    filename=f"eval_debug_{self.account_id}.txt",
                )
            except OSError as exc:
                print(f"[评教诊断] 保存失败：{exc}")

        self.page.runJavaScript(eval_diagnostics_script(), done)

    def _reset_eval_guard(self) -> None:
        if self._eval_state in ("probing", "injecting"):
            self._eval_state = None
            self._abort_eval("评教脚本响应超时，请重试")

    def _on_eval_injected(self, result: object) -> None:
        self._eval_guard.stop()
        self._eval_state = None
        if result not in ("injected", "already"):
            self._abort_eval("脚本注入失败，请刷新评教页面后重试")
            return
        self._set_detail("评教脚本已注入")
        self._eval_status_timer.start()
        if result == "injected" and self._eval_auto_start:
            QTimer.singleShot(800, self._start_eval_script)

    def _start_eval_script(self) -> None:
        if self.task != "评教":
            return
        script = (
            "(function(){var b=document.getElementById('start-btn');"
            "if(!b){return 'no-button';}b.click();return 'started';})()"
        )
        self.page.runJavaScript(script, self._on_eval_started)

    def _on_eval_started(self, result: object) -> None:
        if result == "no-button":
            self._abort_eval("未找到评教助手的开始按钮，请刷新页面重试")
            return
        self._set_detail("评教运行中")

    def _poll_eval_status(self) -> None:
        if self.task != "评教":
            self._eval_status_timer.stop()
            return
        script = (
            "(document.getElementById('status')"
            "?(document.getElementById('status').innerText||'').trim():'')"
        )
        self.page.runJavaScript(script, self._on_eval_status)

    def _on_eval_status(self, text: object) -> None:
        if self.task != "评教":
            self._eval_status_timer.stop()
            return
        message = str(text or "").strip()
        if not message:
            return
        self._set_detail(message)
        if "没有访问权限" in message:
            self._eval_status_timer.stop()
            self._abort_eval("评教内容没有访问权限，请检查账号评教权限")
            return
        if "全部完成" in message or "未找到未评对象" in message:
            self._eval_status_timer.stop()
            self._finish_task("评教", True)
            self._set_detail("评教完成")
            return
        if message == "已停止":
            self._eval_status_timer.stop()
            self._finish_task("评教", False)
            self._set_detail("已停止")

    def stop_evaluation(self) -> None:
        if self.task != "评教":
            return
        script = (
            "(function(){var b=document.getElementById('stop-btn');"
            "if(b){b.click();return 'stopped';}return 'no-button';})()"
        )
        self.page.runJavaScript(script)
        self._eval_status_timer.stop()
        self._eval_timer.stop()
        self._eval_guard.stop()
        self._eval_state = None
        QTimer.singleShot(300, lambda: self._finish_eval_stopped())

    def _finish_eval_stopped(self) -> None:
        if self.task != "评教":
            return
        self._finish_task("评教", False)
        self._set_detail("已停止")

    # ------------------------------------------------------------------ 任务与关闭
    def _finish_task(self, task: str, success: bool) -> None:
        if self.task != task:
            return
        self.task = None
        self.quiet = False
        if task in ("选课", "换课") and not self.logged_in:
            self._emit_state(STATE_OFFLINE, "登录已失效")
        else:
            self._emit_state(STATE_ONLINE, "已登录")
        self.task_finished.emit(self.account_id, task, success)

    def stop_task(self) -> None:
        if self.task == "换课":
            self.swap_job.stop()
            return
        if self.task == "选课":
            self.course.finish()
            return
        if self.task == "评教":
            self.stop_evaluation()
        elif self.task == "导出课表":
            if self._download is not None:
                self._download.cancel()
            self._export_state = None
            self._close_export_popup()
            self._finish_task("导出课表", False)
            self._set_detail("已停止")

    def close(self) -> None:
        if self.task == "换课":
            self.stop_task()
        self.course.cancel()
        self.task = None
        self._attempt += 1
        self._login_in_progress = self.logged_in = False
        self._pending_login = self._login_after = None
        self._login_timeout.stop()
        self._login_poll.stop()
        self._eval_timer.stop()
        self._eval_guard.stop()
        self._eval_status_timer.stop()
        for view in list(self._popups):
            try:
                view.close()
            except Exception:  # noqa: BLE001
                pass
        self._popups.clear()
        self._close_export_popup()
        self.view.setParent(None)
        self.view.deleteLater()
        self.page.deleteLater()
        self.profile.deleteLater()
        self.deleteLater()

    # ------------------------------------------------------------------ 弹窗
    def _on_popup(self, view: QWebEngineView) -> None:
        self._popups.append(view)
        view.destroyed.connect(lambda *_args, v=view: self._forget_popup(v))
        page = view.page()
        if isinstance(page, SessionPage):
            page.alert_received.connect(self._on_alert)
            page.popup_requested.connect(self._on_popup)
        if self._export_state == "exporting":
            self._export_popup = view
            return
        view.setWindowTitle(f"{APP_NAME} - {self.nickname}")
        view.resize(1120, 720)
        view.show()

    def _forget_popup(self, view: QWebEngineView) -> None:
        self._popups = [item for item in self._popups if item is not view]
        if self._export_popup is view:
            self._export_popup = None
