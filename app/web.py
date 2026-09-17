"""教务系统地址等与浏览器无关的常量与纯逻辑。"""

from __future__ import annotations

SYSTEM_URLS = [
    ("外网", "http://jwxt.synu.edu.cn/jwglxt/xtgl/login_slogin.html"),
    ("内网", "http://192.168.186.200/jwglxt/xtgl/login_slogin.html"),
]

DEFAULT_LOGIN_URL = SYSTEM_URLS[0][1]


def is_login_page_url(url: str) -> bool:
    """判断给定 URL 是否仍停留在登录页。"""
    return "login_slogin" in url
