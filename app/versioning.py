"""版本号解析与 Windows 版本资源生成。

版本号以 ``app.meta.APP_VERSION`` 为唯一来源，遵循语义化版本
``MAJOR.MINOR.PATCH``，可选 ``-rc.1`` 之类的预发布后缀。
"""

from __future__ import annotations

import re

from .meta import APP_NAME, APP_VERSION, COPYRIGHT, DEVELOPER

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.\-]+)?$")


def parse_version(version: str = APP_VERSION) -> tuple[int, int, int]:
    """把 ``MAJOR.MINOR.PATCH`` 解析为整数三元组，预发布后缀被忽略。"""
    match = _VERSION_RE.match(version.strip())
    if match is None:
        raise ValueError(f"版本号不符合 MAJOR.MINOR.PATCH：{version!r}")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def windows_version(version: str = APP_VERSION) -> tuple[int, int, int, int]:
    """返回 Windows VERSIONINFO 需要的四段式版本号。"""
    major, minor, patch = parse_version(version)
    return major, minor, patch, 0


def _quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def render_version_info(
    version: str = APP_VERSION,
    app_name: str = APP_NAME,
    developer: str = DEVELOPER,
    copyright_text: str = COPYRIGHT,
) -> str:
    """生成 PyInstaller ``EXE(version=...)`` 可读取的版本资源文本。"""
    major, minor, patch, build = windows_version(version)
    exe_name = f"{app_name}.exe"
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({major}, {minor}, {patch}, {build}),
    prodvers=({major}, {minor}, {patch}, {build}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404b0',
        [
          StringStruct('CompanyName', {_quote(developer)}),
          StringStruct('FileDescription', {_quote(app_name)}),
          StringStruct('FileVersion', {_quote(version)}),
          StringStruct('InternalName', {_quote(app_name)}),
          StringStruct('LegalCopyright', {_quote(copyright_text)}),
          StringStruct('OriginalFilename', {_quote(exe_name)}),
          StringStruct('ProductName', {_quote(app_name)}),
          StringStruct('ProductVersion', {_quote(version)})
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
