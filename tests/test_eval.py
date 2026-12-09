"""评教脚本装载、页面识别与注入代码的单元测试。"""

from __future__ import annotations

import unittest

from app.eval import (
    INJECTED_FLAG,
    build_injection_script,
    page_probe_script,
    read_userscript,
    userscript_path,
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
        self.assertLess(script.index("return 'ok'"), script.index("return 'denied'"))


if __name__ == "__main__":
    unittest.main()
