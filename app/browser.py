"""使用 Playwright 驱动 Edge 打开教务系统并自动登录。"""

from __future__ import annotations

import time

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    sync_playwright,
)

# 预设的教务系统登录地址（同一套系统，外网 / 内网各一个）。
SYSTEM_URLS = [
    ("外网", "http://jwxt.synu.edu.cn/jwglxt/xtgl/login_slogin.html"),
    ("内网", "http://192.168.186.200/jwglxt/xtgl/login_slogin.html"),
]

DEFAULT_LOGIN_URL = SYSTEM_URLS[0][1]


class LoginError(Exception):
    """登录过程中发生错误。"""


def is_login_page_url(url: str) -> bool:
    """判断给定 URL 是否仍停留在登录页。"""
    return "login_slogin" in url


class BrowserSession:
    """持有一个已登录的浏览器会话，供用户继续操作。"""

    def __init__(
        self,
        playwright: Playwright,
        browser: Browser,
        context: BrowserContext,
        page: Page,
    ) -> None:
        self._playwright = playwright
        self._browser = browser
        self._context = context
        self.page = page

    def close(self) -> None:
        try:
            self._browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._playwright.stop()
        except Exception:  # noqa: BLE001
            pass


def open_and_login(
    url: str, username: str, password: str, *, headless: bool = False
) -> BrowserSession:
    """打开浏览器并登录；成功后返回保持打开的会话，失败抛出 LoginError。"""
    playwright = sync_playwright().start()
    try:
        browser = playwright.chromium.launch(channel="msedge", headless=headless)
        context = browser.new_context()
        page = context.new_page()
        _perform_login(page, url, username, password)
        return BrowserSession(playwright, browser, context, page)
    except Exception:
        try:
            playwright.stop()
        except Exception:  # noqa: BLE001
            pass
        raise


def _perform_login(page: Page, url: str, username: str, password: str) -> None:
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_selector("#yhm", timeout=15000)
    page.fill("#yhm", username)
    page.fill("#mm", password)

    dialogs: list[str] = []

    def on_dialog(dialog) -> None:
        dialogs.append(str(dialog.message))
        try:
            dialog.dismiss()
        except Exception:  # noqa: BLE001
            pass

    page.on("dialog", on_dialog)
    _click_login(page)

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not is_login_page_url(page.url):
            return
        if dialogs:
            break
        page.wait_for_timeout(250)

    message = dialogs[-1] if dialogs else _read_login_error(page)
    raise LoginError(message or "登录失败，请检查用户名或密码")


def _click_login(page: Page) -> None:
    selectors = [
        "#dl",
        "button[type='submit']",
        "input[type='submit']",
        "button:has-text('登录')",
        "button:has-text('登 录')",
    ]
    for selector in selectors:
        try:
            page.click(selector, timeout=3000)
            return
        except Exception:  # noqa: BLE001
            continue
    raise LoginError("未找到登录按钮")


def _read_login_error(page: Page) -> str:
    for selector in ["#tips", ".alert-danger", ".login-error", ".error"]:
        try:
            element = page.query_selector(selector)
            if element is not None:
                text = element.inner_text().strip()
                if text:
                    return text
        except Exception:  # noqa: BLE001
            continue
    return ""
