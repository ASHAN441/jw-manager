"""评教助手的脚本装载、页面注入与诊断。"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from .meta import APP_VERSION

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
    """判断评教页状态：``ok`` / ``ok-denied`` / ``denied`` / ``loading`` / ``not-eval``。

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
        "var hasList=text.indexOf('学生评教')!==-1||text.indexOf('未评')!==-1;"
        "var denied=text.indexOf('没有访问权限')!==-1;"
        "if(hasList){return denied?'ok-denied':'ok';}"
        "if(denied){return 'denied';}"
        "var p=location.pathname||'';"
        "if(p.indexOf('/xspjgl/')!==-1){return 'loading';}"
        "return 'not-eval';"
        "})()"
    )


def diagnostics_dir() -> Path:
    """诊断文件保存目录：源码运行在项目 data/，打包后位于 exe 同级 data/。"""
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "data"


def eval_diagnostics_script() -> str:
    """收集评教页及其 iframe 的结构信息，返回 JSON 字符串。"""
    return (
        "(function(){"
        "var out={ua:navigator.userAgent,url:location.href,docs:[]};"
        "var q=[{doc:document,label:'top'}];"
        "while(q.length){"
        "var item=q.shift(),d=item.doc;if(!d)continue;"
        "var e={label:item.label,url:'',title:'',text:'',ids:{},rows:[],links:[]};"
        "try{e.url=d.location.href;}catch(x){}"
        "try{e.title=d.title||'';}catch(x){}"
        "try{e.text=(d.body?d.body.innerText:'').replace(/\\s+/g,' ').slice(0,1200);}catch(x){}"
        "['tempGrid','btn_xspj_tj','btn_xspj_bc','btn_ok','iframeautoheight'].forEach(function(id){"
        "try{e.ids[id]=!!d.getElementById(id);}catch(x){e.ids[id]=null;}});"
        "try{var rs=d.querySelectorAll('tr');"
        "for(var i=0;i<rs.length&&i<20;i++){"
        "e.rows.push({id:rs[i].id||'',"
        "text:(rs[i].innerText||'').replace(/\\s+/g,' ').slice(0,100),"
        "onclick:(rs[i].getAttribute('onclick')||'').slice(0,300)});}}catch(x){}"
        "try{var as=d.querySelectorAll('a[href]');"
        "for(var j=0;j<as.length&&j<30;j++){"
        "var href=as[j].getAttribute('href')||'';"
        "if(href.indexOf('xspj')!==-1||(as[j].innerText||'').indexOf('评教')!==-1){"
        "e.links.push({text:(as[j].innerText||'').trim().slice(0,50),"
        "href:href.slice(0,400)});}}}catch(x){}"
        "out.docs.push(e);"
        "try{var fs=d.querySelectorAll('iframe,frame');"
        "for(var k=0;k<fs.length;k++){"
        "try{if(fs[k].contentDocument){q.push({doc:fs[k].contentDocument,"
        "label:(fs[k].id||fs[k].name||'frame')+' '+(fs[k].src||'')});}}catch(x){}}}catch(x){}"
        "}"
        "return JSON.stringify(out);"
        "})()"
    )


def write_eval_diagnostics(
    payload: str,
    reason: str = "",
    directory: Path | None = None,
    filename: str = "eval_debug.txt",
) -> Path:
    """把诊断结果写入指定文件，返回文件路径。"""
    target_dir = directory or diagnostics_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / filename
    header = (
        f"# 评教诊断 {datetime.now().astimezone().isoformat(timespec='seconds')}"
        f" · v{APP_VERSION}\n"
        f"# 原因: {reason or '未注明'}\n"
    )
    try:
        body = json.dumps(json.loads(payload), ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        body = str(payload)
    path.write_text(header + body + "\n", encoding="utf-8")
    return path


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
