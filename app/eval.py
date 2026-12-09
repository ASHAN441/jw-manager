"""评教助手的脚本装载与页面注入。"""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_FILENAME = "评教助手.user.js"
INJECTED_FLAG = "__evalAssistantInjected"


def userscript_path() -> Path:
    """返回评教脚本路径，兼容源码运行与 PyInstaller 打包。"""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS")) / "app" / "userscripts"
    else:
        base = Path(__file__).resolve().parent / "userscripts"
    return base / SCRIPT_FILENAME


def read_userscript(path: Path | None = None) -> str:
    """读取评教脚本源码。"""
    target = path or userscript_path()
    return target.read_text(encoding="utf-8")


def page_probe_script() -> str:
    """判断当前页面是不是学生评教页，返回 ``ok`` 或 ``not-eval``。"""
    return (
        "(function(){"
        "var p=location.pathname||'';"
        "if(p.indexOf('/xspjgl/')!==-1){return 'ok';}"
        "var t=document.body?document.body.innerText:'';"
        "if(t.indexOf('学生评教')!==-1||t.indexOf('未评')!==-1){return 'ok';}"
        "return 'not-eval';"
        "})()"
    )


def build_injection_script(source: str | None = None) -> str:
    """生成注入代码：补 ``GM_addStyle`` 兼容层、防重复注入并带异常回传。"""
    script = read_userscript() if source is None else source
    return (
        "(function(){"
        f"if(window.{INJECTED_FLAG}){{return 'already';}}"
        f"window.{INJECTED_FLAG}=true;"
        "if(typeof window.GM_addStyle!=='function'){"
        "window.GM_addStyle=function(css){"
        "var s=document.createElement('style');"
        "s.setAttribute('data-eval-assistant','');"
        "s.textContent=css;"
        "(document.head||document.documentElement).appendChild(s);"
        "};}"
        "try{"
        f"{script}"
        "return 'injected';"
        "}catch(e){"
        f"window.{INJECTED_FLAG}=false;"
        "return 'error:'+(e&&e.message?e.message:e);"
        "}"
        "})()"
    )
