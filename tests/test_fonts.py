"""界面字体统一配置的测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtGui import QFontInfo  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton  # noqa: E402

from app import fonts  # noqa: E402
from app.main import STYLESHEET  # noqa: E402

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
# 微软雅黑的中文族名与英文族名指向同一款字体，Qt 在不同平台上报出的名字可能不同。
_SAME_FACE = (fonts.UI_FONT_FAMILY, "微软雅黑")


class FontsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        fonts.install_fonts(cls._app, _ASSETS)
        cls._app.setStyleSheet(STYLESHEET)

    def test_font_file_bundled(self) -> None:
        """微软雅黑随包分发，打包后无需用户自行安装。"""
        path = _ASSETS / "msyh.ttc"
        self.assertTrue(path.exists())
        self.assertGreater(path.stat().st_size, 500_000)

    def test_family_priority(self) -> None:
        """首选微软雅黑，其后为同款英文族名与内置雅黑、黑体回退。"""
        self.assertEqual(fonts.UI_FONT_FAMILIES[0], "Microsoft YaHei")
        self.assertEqual(fonts.UI_FONT_FILES, ("msyh.ttc", "msyhbd.ttc"))
        self.assertEqual(fonts.UI_FONT_FALLBACKS[-1], "SimHei")
        self.assertEqual(len(set(fonts.UI_FONT_FAMILIES)), len(fonts.UI_FONT_FAMILIES))
        self.assertIn("msyh.ttc", fonts.UI_FONT_FILES)

    def test_stylesheet_declares_font_once(self) -> None:
        """全局样式表只有一条字体声明，其余控件字号字重不受影响。"""
        self.assertEqual(STYLESHEET.count("font-family"), 1)
        self.assertTrue(STYLESHEET.lstrip().startswith("* {"))
        self.assertIn(
            'font-family: "Microsoft YaHei", "微软雅黑", "SimHei"',
            STYLESHEET,
        )
        self.assertNotIn('font-family: "Microsoft YaHei"; color', STYLESHEET)

    def test_widgets_resolve_to_ui_font(self) -> None:
        """按钮、输入框等可见文本都解析到同一字体族列表。"""
        for widget in (QPushButton("按钮"), QLineEdit("输入框")):
            widget.show()
            try:
                self.assertEqual(widget.font().families(), list(fonts.UI_FONT_FAMILIES))
                self.assertIn(QFontInfo(widget.font()).family(), _SAME_FACE)
                self.assertFalse(QFontInfo(widget.font()).italic())
            finally:
                widget.close()

    def test_size_and_weight_unchanged(self) -> None:
        """换字体不动字号与字重：默认 10pt，主按钮仍为 600 粗体。"""
        button = QPushButton("导出")
        button.setObjectName("export")
        button.show()
        try:
            self.assertEqual(button.font().pointSizeF(), 10.0)
            self.assertTrue(QFontInfo(button.font()).bold())
        finally:
            button.close()

    def test_missing_font_files_still_stable(self) -> None:
        """字体文件缺失时按回退族名走，不抛异常也不丢字号。"""
        try:
            with tempfile.TemporaryDirectory() as tmp:
                registered = fonts.install_fonts(self._app, tmp)
            self.assertEqual(registered, [])
            font = self._app.font()
            self.assertEqual(font.families(), list(fonts.UI_FONT_FAMILIES))
            self.assertEqual(font.pointSizeF(), 10.0)
            self.assertTrue(QFontInfo(font).family())
        finally:
            fonts.install_fonts(self._app, _ASSETS)


if __name__ == "__main__":
    unittest.main()
