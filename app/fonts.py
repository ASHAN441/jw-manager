"""界面字体的统一定义与加载。

全界面（标题、正文、按钮、输入框、菜单、提示信息）共用同一套字体族，
修改这里即可一次性替换所有可见文本的字体。字号、字重、行高与颜色仍由
各处的样式声明控制，不在此处干预。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

# 首选字体「得意黑」（Smiley Sans，随包内置）。
UI_FONT_FAMILY = "得意黑"
# 回退顺序：同款字体的英文族名 → 系统/内置雅黑 → 黑体，保证缺字时不出现方块或乱码。
UI_FONT_FALLBACKS: tuple[str, ...] = ("Smiley Sans", "Microsoft YaHei", "SimHei")
UI_FONT_FAMILIES: tuple[str, ...] = (UI_FONT_FAMILY, *UI_FONT_FALLBACKS)
# 随应用分发的字体文件；得意黑缺失时仍可用内置雅黑回退。
UI_FONT_FILES: tuple[str, ...] = ("SmileySans-Oblique.ttf", "msyh.ttc", "msyhbd.ttc")
# 与改动前的应用默认字号保持一致。
UI_FONT_POINT_SIZE = 10


def qss_font_family(families: Sequence[str] = UI_FONT_FAMILIES) -> str:
    """返回可直接写进 Qt 样式表的字体族列表（含引号与逗号分隔）。"""
    return ", ".join(f'"{name}"' for name in families)


UI_FONT_QSS = qss_font_family()


def font_files(asset_dir: Path | str) -> list[Path]:
    """列出实际存在的字体文件，顺序即注册顺序。"""
    base = Path(asset_dir)
    return [base / name for name in UI_FONT_FILES if (base / name).exists()]


def load_font_files(asset_dir: Path | str) -> list[str]:
    """把随包字体注册进 Qt 字体库，返回注册成功的族名。"""
    from PySide6.QtGui import QFontDatabase

    families: list[str] = []
    for path in font_files(asset_dir):
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id < 0:
            continue
        families.extend(QFontDatabase.applicationFontFamilies(font_id))
    return families


def build_app_font(families: Iterable[str] = UI_FONT_FAMILIES):
    """构造应用默认字体：字体族按回退顺序排列，字号保持原值。"""
    from PySide6.QtGui import QFont

    font = QFont()
    font.setFamilies(list(families))
    font.setPointSize(UI_FONT_POINT_SIZE)
    return font


def install_fonts(app, asset_dir: Path | str) -> list[str]:
    """注册随包字体并设为应用默认字体，返回 Qt 实际识别到的族名。"""
    families = load_font_files(asset_dir)
    app.setFont(build_app_font())
    return families
