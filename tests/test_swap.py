"""真实 Qt WebEngine + 本地模拟教务页，不访问学校网站。"""
import json
import os
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-background-timer-throttling")

from PySide6.QtWidgets import QApplication, QMessageBox

from app.storage import AccountStore
from app.swap import SwapJob, SwapPage, smart_seconds
from app.ui.main_window import MainWindow


HTML = """<!doctype html><meta charset=utf-8>
<a id="outer_xkxx">选课信息 已选 0</a>
<ul id="nav_tab"><li><a onclick="this.parentNode.className='active'">通识选修课</a></li></ul>
<input placeholder="可输入课程号/课程名称"><button name=query onclick="query()">查询</button>
<div>最高 45 本学期已选学分 17</div>
<section></section><main></main><div class=modal hidden></div>
<script>
const cfg=CONFIG, modal=document.querySelector('.modal');
const section=document.querySelector('section');
const record=event=>localStorage.events=(localStorage.events||'')+event;
function own(v){
 localStorage.mine=v?'yes':'no';
 document.querySelector('#outer_xkxx').innerText='选课信息 已选 '+Number(v);
 section.innerHTML=v?'<ul id="right_ul_25709456"><li id="right_ABC">已选上<span title="服务营销（网课）-0002">服务</span><button onclick="ask(false)">退选</button></li></ul>':'';
}
function ask(v){
 modal.hidden=false;
 modal.innerHTML=(v?'您确定要选择该课程吗？':'您确定要退掉该课程吗？')+'<button id=btn_confirm>确认</button>';
 document.querySelector('#btn_confirm').onclick=()=>{
   record(v?'S':'D');own(v);modal.hidden=true;
 }
}
function query(){
 if(document.querySelector('input').value!=='25709456')return;
 record('Q');
 const n=+(localStorage.n||0)+1;
 localStorage.n=n;
 const count=n>cfg.full?'499/500':'已满';
 document.querySelector('main').innerHTML='<div class=panel-info><div class=kc_head><h3>(25709456)服务营销 - 2.0 学分 状态：未选</h3></div>'+
 '<table><tr id=tr_OTHER><td>服务营销-0001</td><td class=rsxx>1/500</td><td><button id=btn-xk-OTHER onclick="record(9)">选课</button></td></tr>'+
 '<tr id=tr_ABC><td class=jxbmc>服务营销-'+cfg.num+'</td><td class=rsxx>'+count+'</td><td><button id=btn-xk-ABC onclick="ask(true)">选课</button></td></tr></table></div>';
}
own(localStorage.mine?localStorage.mine==='yes':cfg.a);
</script>"""


class SwapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        store = AccountStore(":memory:", Mock(encrypt=lambda s:s))
        self.addCleanup(store.close)
        w = self.window = MainWindow(store)
        self.addCleanup(w.close)
        self.sessions = []
        self.config = {}
        for i in range(4):
            s = w._ensure_session(store.add_account(f"测试{i}", f"user{i}", "x"))
            self.sessions.append(s)
            s.logged_in, s.state = True, "online"
            self.config[s.profile] = dict(a=i%2==0, full=3 if i==1 else 0, num="0002")
        def load(page, url):
            page.setHtml(HTML.replace("CONFIG", json.dumps(self.config[page.profile()])), url)
        mock = patch.object(SwapPage,"load", load)
        mock.start()
        self.addCleanup(mock.stop)
        w._swap_button.click()
        self.dialog = w._swap_dialog

    def wait(self, condition):
        end = time.monotonic()+15
        while not condition() and time.monotonic()<end:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(condition(),[list(p.job.logs) for p in self.dialog.panels()])

    def pair(self):
        self.dialog.add.click()
        p = self.dialog.tabs.currentWidget()
        self.wait(lambda:p.check.isEnabled() or not p.job.active)
        self.assertTrue(p.job.active, list(p.job.logs))
        p.check.click()
        return p

    def test_two_groups(self):
        one = self.pair()
        with self.assertRaises(ValueError):
            SwapJob(self.dialog,self.sessions[0],self.sessions[2]).reserve()
        two = self.pair()
        self.assertFalse(self.dialog.add.isEnabled())
        self.wait(lambda:all(p.start.isEnabled() for p in [one,two]))
        self.assertEqual(one.job.capacity,"已满")
        self.assertEqual(two.job.capacity,"499/500")
        with patch.object(QMessageBox,"exec",return_value=QMessageBox.StandardButton.No):
            one.start.click()
        self.assertIsNone(one.job.started)
        with patch.object(QMessageBox,"exec",return_value=QMessageBox.StandardButton.Yes):
            one.mode.setCurrentIndex(0)
            two.mode.setCurrentIndex(1)
            two.seconds.setValue(7)
            two.forever.setChecked(False)
            two.minutes.setValue(12)
            self.assertEqual((two.job.fixed_seconds,two.job.max_minutes),(7,12))
            self.assertIsNone(one.job.fixed_seconds)
            self.assertIsNone(one.job.max_minutes)
            one.start.click()
            two.start.click()
            self.assertFalse(one.mode.isEnabled())
        self.dialog.hide()
        self.wait(lambda:not one.job.active and not two.job.active)
        for p in [one,two]:
            self.assertEqual(p.job.phase,"换课完成",list(p.job.logs))
        self.assertLess(one.job.dropped,one.job.completed)
        self.assertLess(two.job.completed,two.job.dropped)
        self.assertEqual(one.job.count,3)
        self.assertIn("1 秒后重新查询",one.log.toPlainText())
        self.assertIn("耗时",one.log.toPlainText())
        self.assertEqual(len(json.loads(self.window._store.get_setting("swap_history"))),2)
        self.assertFalse(any(s.is_busy for s in self.sessions))

    def test_cancel_and_mismatch(self):
        self.config[self.sessions[1].profile]["num"]="0003"
        one = self.pair()
        two = self.pair()
        self.wait(lambda:not one.job.active and two.start.isEnabled())
        self.assertIn("不匹配",one.log.toPlainText())
        self.assertFalse(hasattr(one.job,"drop_sent"))
        self.sessions[3].stop_task()
        self.assertFalse(two.job.active)
        self.assertFalse(any(s.is_busy for s in self.sessions))

    def test_stop_one_during_query(self):
        one = self.pair()
        two = self.pair()
        self.wait(lambda:one.start.isEnabled() and two.start.isEnabled())
        one.job.begin()
        self.sessions[0].stop_task()
        self.assertFalse(one.job.active)
        self.assertFalse(hasattr(one.job,"drop_sent"))
        self.assertTrue(two.job.active)
        self.assertTrue(two.start.isEnabled())
        two.stop.click()
        self.assertFalse(any(s.is_busy for s in self.sessions))

    def test_five_disjoint_groups_and_logout(self):
        for i in range(4, 10):
            aid = self.window._store.add_account(f"测试{i}", f"user{i}", "x")
            s = self.window._ensure_session(aid)
            s.logged_in, s.state = True, "online"
            self.sessions.append(s)
            self.config[s.profile] = dict(a=i%2==0, full=0, num="0002")
        self.dialog.refresh()
        for _ in range(5):
            self.dialog.add.click()
        groups = self.dialog.panels()
        self.assertEqual(len(groups), 5)
        self.wait(lambda:all(p.check.isEnabled() for p in groups))
        for p in groups:
            p.check.click()
        self.wait(lambda:all(p.start.isEnabled() for p in groups))
        for p in groups:
            p.mode.setCurrentIndex(0)
            p.job.begin()
        self.sessions[0].logged_in=False
        self.wait(lambda:not any(p.job.active for p in groups))
        self.assertEqual(groups[0].job.phase,"已停止")
        self.assertFalse(hasattr(groups[0].job,"drop_sent"))
        self.assertTrue(all(p.job.phase=="换课完成" for p in groups[1:]))
        self.assertFalse(any(s.is_busy for s in self.sessions))

    def test_default_three_seconds(self):
        panel = self.pair()
        self.wait(lambda: panel.start.isEnabled())
        self.assertEqual(panel.mode.currentText(), "固定间隔查询")
        self.assertTrue(panel.seconds.isEnabled())
        self.assertEqual(panel.seconds.value(), 3)
        panel.job.begin()
        self.wait(lambda: panel.job.phase == "等待余量")
        self.assertEqual(panel.job.count, 2)
        self.assertEqual(panel.job.timer.interval(), 3000)
        self.assertIn("3 秒后重新查询", panel.log.toPlainText())
        panel.stop.click()

    def test_prefill_never_substitutes_an_unavailable_account(self):
        d = self.dialog
        ids = [s.account_id for s in self.sessions]
        d.prefill([ids[2], ids[1]])
        self.assertEqual((d.a.currentData(), d.b.currentData()), (ids[2], ids[1]))
        d.b.setCurrentIndex(d.a.currentIndex())
        self.assertFalse(d.add.isEnabled())
        d.lookup.setText("user3")
        self.assertTrue(d.add.isEnabled())
        self.assertEqual(d.b.currentData(), ids[3])
        d.lookup.setText("不存在")
        self.assertFalse(d.add.isEnabled())
        d.lookup.clear()
        d.prefill([ids[2], 999])
        self.assertFalse(d.add.isEnabled())
        self.assertIsNone(d.b.currentData())
        self.assertEqual(d.panels(), [])

    def test_manual_strategy(self):
        panel = self.pair()
        self.wait(lambda: panel.start.isEnabled())
        panel.course_filter.setText("不存在")
        self.assertFalse(panel.start.isEnabled())
        panel.course_filter.clear()
        self.assertTrue(panel.start.isEnabled())
        panel.seconds.setValue(1.725)
        panel.reference.setValue(2100)
        panel.forever.setChecked(False)
        panel.minutes.setValue(35.25)
        j = panel.job
        self.assertEqual((j.fixed_seconds, j.reference_seconds, j.max_minutes), (1.725, 2100, 35.25))
        panel.mode.setCurrentIndex(0)
        panel.bounds.setText("5，3")
        self.assertFalse(panel.start.isEnabled())
        panel.delays.setText("2,4.25,6")
        panel.bounds.setText("5,15")
        self.assertTrue(panel.start.isEnabled())
        self.assertEqual(smart_seconds(5, j.bounds, j.delays), 4.25)
        panel.mode.setCurrentIndex(1)
        j.begin()
        self.wait(lambda: j.phase == "等待余量")
        self.assertEqual(j.timer.interval(), 1725)
        self.assertFalse(panel.reference.isEnabled())
        panel.stop.click()

    def test_schedule_boundaries(self):
        self.assertEqual([smart_seconds(x) for x in (0,9.99,10,29.9,30,119.9,120,299.9,300,900)],
                         [1,1,2,2,3,3,5,5,10,10])

    def test_fixed_backoff_and_deadline(self):
        p = self.pair()
        self.wait(lambda:p.start.isEnabled())
        p.mode.setCurrentIndex(1)
        p.seconds.setValue(6)
        p.forever.setChecked(False)
        p.minutes.setValue(1)
        j = p.job
        j.begin()
        self.wait(lambda:j.phase=="等待余量")
        self.assertIn("下次查询",j.timing())
        self.assertEqual(j.timer.interval(),6000)
        self.assertAlmostEqual(j.deadline-j.dropped,60)
        with patch("app.swap.monotonic",return_value=j.dropped+7):
            j.tick()
            serial=j.serial
            j.receive(serial,'{"error":"查询受限","transient":true}')
            self.assertEqual(j.timer.interval(),30000)
            j.receive(serial,'{"cap":"1/2","free":true}')
            self.assertFalse(j.submitted)
        with patch("app.swap.monotonic",return_value=j.dropped+37):
            j.tick()
            j.problem("查询超时",True)
            self.assertIn("距停止",j.timing())
            self.assertEqual(j.timer.interval(),23000)
        with patch("app.swap.monotonic",return_value=j.deadline):
            j.tick()
        self.assertFalse(j.active)
        self.assertFalse(j.timer.isActive())
        self.assertIn("最长等待时间",p.log.toPlainText())
