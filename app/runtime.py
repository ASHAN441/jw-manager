"""运行时 Chromium 参数。

多账号会话中只有当前账号的页面可见，后台会话的 QtWebEngine 页面处于 hidden
状态。Chromium 会节流隐藏页面的定时器，导致评教脚本里的 setTimeout 等待
和鼠标轨迹变慢。这里在 QtWebEngine 初始化前追加反节流参数。
"""

from __future__ import annotations

import os

BACKGROUND_FLAGS = (
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
)


def merge_chromium_flags(existing: str) -> str:
    """把反节流参数合并到已有的 QTWEBENGINE_CHROMIUM_FLAGS 中。"""
    flags = [part for part in (existing or "").split() if part]
    for flag in BACKGROUND_FLAGS:
        if flag not in flags:
            flags.append(flag)
    return " ".join(flags)


def prepare_chromium_flags() -> None:
    """在当前进程设置 QtWebEngine 参数，必须在导入 QtWebEngine 前调用。"""
    current = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = merge_chromium_flags(current)
