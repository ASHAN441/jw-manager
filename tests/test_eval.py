"""评教脚本装载、页面识别与注入代码的单元测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app import meta
from app.eval import (
    INJECTED_FLAG,
    build_injection_script,
    eval_diagnostics_script,
    page_probe_script,
    read_userscript,
    userscript_path,
    write_eval_diagnostics,
)


class EvalScriptTest(unittest.TestCase):
    def test_userscript_is_packaged(self) -> None:
        path = userscript_path()
        self.assertTrue(path.is_file(), path)
        source = read_userscript()
        self.assertIn("@name         评教助手", source)
        self.assertIn("GM_addStyle", source)
        self.assertIn("btn_xspj_tj", source)

    def test_userscript_supports_iframes(self) -> None:
        source = read_userscript()
        self.assertIn("function collectDocuments()", source)
        self.assertIn("contentDocument", source)
        self.assertIn("findById('btn_xspj_tj')", source)
        self.assertIn("queryAll('input.radio-pjf[type=\"radio\"]')", source)

    def test_userscript_selects_grid_rows(self) -> None:
        source = read_userscript()
        self.assertIn("async function selectEvaluationRow", source)
        self.assertIn("target.closest('tr')", source)
        self.assertIn("jqGrid('setSelection'", source)
        self.assertIn("selectEvaluationRow(nextTarget)", source)
        self.assertIn("评教内容没有访问权限，已停止", source)

    def test_userscript_direct_clicks_in_hidden_page(self) -> None:
        source = read_userscript()
        self.assertIn("document.visibilityState === 'hidden'", source)
        self.assertIn("element.click();", source)

    def test_userscript_selects_excellent_only(self) -> None:
        source = read_userscript()
        self.assertIn("全部选择评价指标（优秀）", source)
        self.assertIn("options.find(r => r.value === '0')", source)
        self.assertNotIn("Math.floor(Math.random() * (maxIdx + 1))", source)

    def test_injection_adds_gm_addstyle_shim(self) -> None:
        script = build_injection_script("window.__demo = 1;")
        self.assertIn("window.GM_addStyle=function(css)", script)
        self.assertIn("window.__demo = 1;", script)

    def test_injection_guards_duplicate_runs(self) -> None:
        script = build_injection_script("/* noop */")
        self.assertIn(INJECTED_FLAG, script)
        self.assertIn("return 'already'", script)
        self.assertIn("return 'injected'", script)
        self.assertIn("return 'error:'", script)

    def test_probe_script_recognizes_eval_pages(self) -> None:
        script = page_probe_script()
        self.assertIn("/xspjgl/", script)
        self.assertIn("学生评教", script)
        self.assertIn("未评", script)
        self.assertIn("没有访问权限", script)
        self.assertIn("iframe,frame", script)
        self.assertIn("return 'loading'", script)
        self.assertIn("return 'denied'", script)
        self.assertIn("return 'not-eval'", script)
        self.assertIn("return denied?'ok-denied':'ok'", script)

    def test_diagnostics_script_collects_frames(self) -> None:
        script = eval_diagnostics_script()
        self.assertIn("navigator.userAgent", script)
        self.assertIn("iframe,frame", script)
        self.assertIn("tempGrid", script)
        self.assertIn("btn_xspj_tj", script)
        self.assertIn("onclick", script)
        self.assertIn("JSON.stringify", script)

    def test_write_diagnostics_creates_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = '{"ua": "test", "docs": [{"ids": {"tempGrid": true}}]}'
            path = write_eval_diagnostics(payload, "denied", Path(tmp))
            self.assertTrue(path.is_file())
            text = path.read_text(encoding="utf-8")
            self.assertIn("评教诊断", text)
            self.assertIn(f"v{meta.APP_VERSION}", text)
            self.assertIn("原因: denied", text)
            self.assertIn('"tempGrid": true', text)

    def test_write_diagnostics_custom_filename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_eval_diagnostics("{}", "test", Path(tmp), "eval_debug_3.txt")
            self.assertEqual(path.name, "eval_debug_3.txt")
            self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()
