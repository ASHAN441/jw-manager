"""教务系统地址等与浏览器无关的常量与纯逻辑。"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

SYSTEM_URLS = [
    ("外网", "http://jwxt.synu.edu.cn/jwglxt/xtgl/login_slogin.html"),
    ("内网", "http://192.168.186.200/jwglxt/xtgl/login_slogin.html"),
]

DEFAULT_LOGIN_URL = SYSTEM_URLS[0][1]
TIMETABLE_PATH = "/kbcx/xskbcx_cxXskbcxIndex.html"
TIMETABLE_QUERY = "gnmkdm=N2151&layout=default"
EVALUATION_PATH = "/xspjgl/xspj_cxXspjIndex.html"
EVALUATION_QUERY = "doType=details&gnmkdm=N401605&layout=default"


def is_login_page_url(url: str) -> bool:
    """判断给定 URL 是否仍停留在登录页。"""
    return "login_slogin" in url


def external_login_url(text: str) -> str:
    """返回外部浏览器使用的登录地址，空值回退到默认地址。"""
    return text.strip() or DEFAULT_LOGIN_URL


_QT_UA_RE = re.compile(r"\s*QtWebEngine/[\d.]+")


def standard_user_agent(user_agent: str) -> str:
    """去掉 QtWebEngine 标识，使用标准 Chromium User-Agent。"""
    return _QT_UA_RE.sub("", user_agent).strip()


def _page_url(login_url: str, path: str, query: str) -> str:
    parts = urlsplit(login_url)
    prefix = "/jwglxt"
    if "/xtgl/" in parts.path:
        prefix = parts.path.split("/xtgl/")[0]
    return urlunsplit((parts.scheme, parts.netloc, f"{prefix}{path}", query, ""))


def timetable_url(login_url: str) -> str:
    """根据登录页地址推导出同一主机的学生课表查询地址。"""
    return _page_url(login_url, TIMETABLE_PATH, TIMETABLE_QUERY)


def evaluation_url(login_url: str) -> str:
    """根据登录页地址推导出同一主机的学生评教地址。"""
    return _page_url(login_url, EVALUATION_PATH, EVALUATION_QUERY)


def course_url(login_url: str) -> str:
    return _page_url(login_url, "/xsxk/zzxkyzb_cxZzxkYzbIndex.html",
                     "gnmkdm=N253512&layout=default")
