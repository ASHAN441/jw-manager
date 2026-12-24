"""用真实 QtWebEngine 和离线 HTML 验证独立账号、后台保活与选课状态。"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-background-timer-throttling")

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtWebEngineWidgets import QWebEngineView

from app.storage import AccountStore
from app.ui.main_window import MainWindow
from app.web import SYSTEM_URLS, course_url


HTML = """<!doctype html><meta charset="utf-8">
<ul id="nav_tab"><li><a onclick="this.parentNode.className='active';events.push('tab')">通识选修课</a></li></ul>
<button name="query" onclick="queryList()">查询</button><main></main>
<div class="modal" hidden></div>
<script>
const events=[];
function panel(name,id,cap){
 return '<div class="panel-info"><div class="kc_head"><h3><span id="kcmc_'+id+'"><a>'+name+
 '</a></span> 状态：未选</h3><a class="expand_close expand1" onclick="this.parentNode.nextElementSibling.hidden=false">展开</a></div>'+
 '<table hidden><tr><td class="jxbmc">'+name+'-0001</td><td class="rsxx">'+cap+'</td>'+
 '<td><button id="btn-xk-'+id+'" onclick="choose('+id+')">选课</button></td></tr></table></div>';
}
function queryList(){
 events.push('query');
 document.querySelector('main').innerHTML=panel('无关课程',0,'1/20')+
 panel('课程KEY',1,'20/20')+panel('课程KEY',2,'19/20')+
 panel('课程KEY',3,'18/20');
}
function popup(msg,cb){
 const box=document.querySelector('.modal');
 box.hidden=false;box.innerHTML=msg+'<button id="btn_ok">确定</button>';
 box.lastChild.onclick=()=>{box.hidden=true;events.push(msg);if(cb)cb()};
}
function choose(id){
 events.push(id);
 if(id===2)return popup('该教学班已无余量，不可选！');
 popup('是否确认选课？',()=>popup('选课成功'));
}
</script>"""


class CourseIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cipher = Mock(encrypt=lambda s: s, decrypt=lambda b: b)
        store = AccountStore(Path(tmp.name)/"test.db", cipher)
        self.addCleanup(store.close)
        self.window = w = MainWindow(store)
        self.addCleanup(w.close)
        w.resize(1410, 840)
        w.show()
        self.first = w._ensure_session(store.add_account("林一宁", "u1", "x"))
        self.second = w._ensure_session(store.add_account("陈星宇", "u2", "x"))
        for s in (self.first, self.second):
            s.logged_in = True
            s.state = "online"
        w._activate_account(self.first.account_id)
        w._course_button.click()
        self.dock = w._course_dock
        self.app.processEvents()

    def wait(self, condition):
        end = time.monotonic() + 16
        while not condition() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(condition(), [list(s.course.logs) for s in (self.first,self.second)])

    def test_major_category(self):
        s, d = self.first, self.dock
        d.category.setCurrentIndex(0)
        self.assertEqual(s.course.category, "主修课程")
        self.assertFalse(d.go.isEnabled())
        self.assertEqual(self.second.course.category, "通识选修课")
        html = HTML.replace("通识选修课", """主修课程</a></li>
            <li><a onclick="events.push('wrong')">通识选修课""")
        self.check_pick_and_run(html)
        self.assertFalse(s.course.active)

    def test_pick_exact_and_history(self):
        self.check_pick_and_run(HTML)
        s = self.first
        for i in range(205):
            s.course.note(f"记录{i}")
        store = s.course.store
        self.assertTrue(any(x.endswith("记录0") for x in store.course_history(s.account_id)))
        self.assertFalse(store.course_history(self.second.account_id))

    def check_pick_and_run(self, html):
        s, d = self.first, self.dock
        html = html.replace("无关课程", "课程KEY进阶")
        loaded = []
        s.view.loadFinished.connect(loaded.append)
        s.view.setHtml(html + "<script>document.querySelector('a').click();queryList()</script>", course_url(s.base_url))
        self.wait(lambda: any(loaded))
        with patch.object(QMessageBox, "information") as info, patch(
                "app.ui.course_dock.QInputDialog.getItem", return_value=("课程KEY", True)) as pick:
            d.pick.click()
            self.wait(lambda: s.course.exact or info.called)
            info.assert_not_called()
            self.assertEqual(pick.call_args.args[3], ["课程KEY", "课程KEY进阶"])
        with patch.object(QWebEngineView, "load", lambda view, url: view.setHtml(html, url)):
            self.assertTrue(s.course.start())
        self.wait(lambda: not s.course.active)
        events = []
        s.page.runJavaScript("JSON.stringify(events)", events.append)
        self.wait(lambda: bool(events))
        self.assertNotIn(0, json.loads(events[0]))
        self.assertIn(3, json.loads(events[0]))
        self.assertNotIn("wrong", json.loads(events[0]))

    def test_concurrent(self):
        w, d = self.window, self.dock
        a, b = self.first.course, self.second.course
        def load(view, url):
            key = '网课' if view is self.first.view else '艺术'
            view.setHtml(HTML.replace("KEY",key),url)
        with patch.object(QWebEngineView, "load", load), patch.object(
                QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            d.go.click()
            w._activate_account(self.second.account_id)
            d.key.setText("艺术")
            d.edit()
            d.go.click()
        self.assertTrue(a.active and b.active)
        self.assertFalse(a.start())
        self.wait(lambda: a.status == b.status == "检查中")
        d.go.click()
        self.assertEqual(b.status, "已暂停")
        self.assertEqual(a.keyword, "网课")
        self.assertEqual(b.keyword, "艺术")
        self.wait(lambda:not a.active)
        self.assertEqual(a.status,"已选上",list(a.logs))
        self.assertEqual(b.status,"已暂停")
        d.go.click()
        w._activate_account(self.first.account_id)
        self.assertEqual(d.key.text(),"网课")
        d.fold.click()
        self.assertTrue(d.isFloating() and d.content.isHidden())
        d.fold.click()
        d.detach.click()
        self.assertFalse(d.isFloating())
        d.hide()
        self.wait(lambda:not b.active)
        self.assertEqual(b.status,"已选上",list(b.logs))
        for s in (self.first,self.second):
            events=[]
            s.page.runJavaScript("JSON.stringify(events)",events.append)
            self.wait(lambda:bool(events))
            self.assertEqual(json.loads(events[0]),["tab","query",2,"该教学班已无余量，不可选！",3,"是否确认选课？","选课成功"])

    def test_guards_and_stop(self):
        a=self.first.course
        self.first.base_url="https://example.invalid/login"
        self.assertFalse(a.start())
        self.first.base_url=SYSTEM_URLS[1][1]
        self.assertTrue(course_url(self.first.base_url).startswith("http://192.168.186.200/"))
        with patch.object(QWebEngineView,"load"):
            self.assertTrue(a.start())
            epoch=a.epoch
            self.first.stop_task()
            a.receive(epoch,'{"kind":"success","message":"late","delay":1}')
            self.assertEqual(a.status,"已停止")
            self.assertFalse(a.timer.isActive() or a.watch.isActive())
            self.assertFalse(self.first.is_busy)

    def test_timetable_isolated_from_selection_page(self):
        with patch.object(QWebEngineView, "load") as load:
            self.window._schedule_button.click()
            view = self.window._schedule.widget()
            self.assertIsNot(view, self.first.view)
            self.assertIs(view.page().profile(), self.first.profile)
            load.assert_called_once()
            self.window._activate_account(self.second.account_id)
            self.assertIsNone(self.window._schedule.widget())
            self.assertTrue(self.window._schedule.isHidden())

    def test_manual_parameters_follow_session(self):
        d = self.dock
        d.goal.setValue(4)
        d.delay.setValue(1.375)
        self.window._activate_account(self.second.account_id)
        self.assertEqual((d.goal.value(), d.delay.value()), (1, 10))
        self.window._activate_account(self.first.account_id)
        self.assertEqual((d.goal.value(), d.delay.value()), (4, 1.375))
        d.exact.click()
        self.assertEqual((self.first.course.goal, d.goal.value()), (1, 1))
        self.assertFalse(d.goal.isEnabled())

    def test_two_different_courses(self):
        t = self.first.course
        d = self.dock
        d.goal.setValue(2)
        d.edit()
        self.assertEqual(self.second.course.goal, 1)
        html = HTML.replace("KEY","网课").replace("panel('课程网课',3,'18/20');",
            "panel('课程网课',3,'18/20')+panel('课程网课',4,'1/5')+panel('艺术网课',5,'1/5')+panel('其他网课',6,'1/5');")
        with patch.object(QWebEngineView,"load",lambda v,url:v.setHtml(html,url)):
            self.assertTrue(t.start())
        self.wait(lambda:t.completed == 1)
        self.assertFalse(d.goal.isEnabled())
        t.pause()
        self.assertEqual(d.go.text(), "继续")
        d.go.click()
        self.wait(lambda:not t.active)
        self.assertEqual((t.status,t.completed),("已选上",2))
        events=[]
        self.first.page.runJavaScript("JSON.stringify(events)",events.append)
        self.wait(lambda:bool(events))
        self.assertEqual([v for v in json.loads(events[0]) if isinstance(v,int)],[2,3,5])

    def test_unknown_popup(self):
        a=self.first.course
        with patch.object(QWebEngineView,"load",lambda v,url:v.setHtml(
                HTML.replace("KEY","网课").replace("该教学班已无余量，不可选！","确认退选？"),url)):
            self.assertTrue(a.start())
        self.wait(lambda:a.status=="已暂停")
        self.assertFalse(a.timer.isActive())
        self.first.stop_task()
        self.assertFalse(a.active)

    def test_empty_then_more_and_session_close(self):
        s = self.first
        t = s.course
        self.dock.delay.setValue(1.375)
        html = HTML.replace("KEY","网课").replace("events.push('query');", """
        events.push('query');
        if(events.length===2){
          document.querySelector('main').innerText='该类型无可选课程！';
          return;
        }
        """).replace("panel('课程网课',3,'18/20');", """
        '<a onclick="this.outerHTML=panel(&quot;课程网课&quot;,3,&quot;18/20&quot;)">点此查看更多</a>';
        """)
        with patch.object(QWebEngineView,"load",lambda v,url:v.setHtml(html,url)):
            self.assertTrue(t.start())
        self.wait(lambda:t.status=="等待重查")
        self.assertEqual(t.timer.interval(), 1375)
        self.assertGreater(t.round, 0)
        t.timer.start(1)
        self.wait(lambda:not t.active)
        self.assertEqual(t.status,"已选上")
        self.assertTrue(any("加载更多" in line for line in t.logs))
        with patch.object(QWebEngineView,"load"):
            self.assertTrue(t.start())
            with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
                self.window._close_active_session()
            self.assertIs(self.dock.task,self.second.course)
            self.assertFalse(t.watch.isActive())

    def test_cancel_and_manual_confirmation(self):
        s = self.first
        d = self.dock
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
            d.go.click()
        self.assertFalse(s.is_busy)
        d.auto.click()
        with patch.object(QWebEngineView,"load",lambda v,url:v.setHtml(HTML.replace("KEY","网课"),url)):
            self.assertTrue(s.course.start())
        self.wait(lambda:s.course.status=="已暂停")
        self.assertIn("手动处理", s.course.logs[0])
        s.stop_task()
