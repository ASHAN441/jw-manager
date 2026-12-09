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
    """判断评教页状态：``ok`` / ``denied`` / ``loading`` / ``not-eval``。

    会遍历同源 iframe/frame，因为正方评教的课程列表和表单可能分处不同文档。
    """
    return (
        "(function(){"
        "function collect(){var docs=[document],q=[document];"
        "while(q.length){var d=q.shift(),fs=[];"
        "try{fs=d.querySelectorAll('iframe,frame');}catch(e){continue;}"
        "for(var i=0;i<fs.length;i++){try{var c=fs[i].contentDocument;"
        "if(c&&docs.indexOf(c)===-1){docs.push(c);q.push(c);}}catch(e){}}}"
        "return docs;}"
        "var docs=collect(),text='';"
        "for(var i=0;i<docs.length;i++){"
        "try{text+=(docs[i].body?docs[i].body.innerText:'')+'\\n';}catch(e){}}"
        "if(text.indexOf('没有访问权限')!==-1){return 'denied';}"
        "if(text.indexOf('学生评教')!==-1||text.indexOf('未评')!==-1){return 'ok';}"
        "var p=location.pathname||'';"
        "if(p.indexOf('/xspjgl/')!==-1){return 'loading';}"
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
