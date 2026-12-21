# -*- mode: python ; coding: utf-8 -*-

import os
import sys

# 版本号唯一来源是 app/meta.py；构建时生成 Windows 版本资源，避免手工同步。
_project_root = globals().get("SPECPATH") or os.getcwd()
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from app.versioning import render_version_info  # noqa: E402

_version_info_path = os.path.join(_project_root, "build", "version_info.txt")
os.makedirs(os.path.dirname(_version_info_path), exist_ok=True)
with open(_version_info_path, "w", encoding="utf-8") as _f:
    _f.write(render_version_info())


a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('app.ico', '.'),
        ('assets/SmileySans-Oblique.ttf', '.'),
        ('assets/msyh.ttc', '.'),
        ('assets/msyhbd.ttc', '.'),
        ('app/userscripts/course.js', 'app/userscripts'),
        ('app/userscripts/swap.js', 'app/userscripts'),
        ('app/userscripts/评教助手.user.js', 'app/userscripts'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# 用系统当前版本的 VC++ 运行库替换 PyInstaller 自动收集的旧版本，
# 并补上 msvcp140.dll 等依赖，避免 Qt6Core.dll 加载失败。
_system32 = r"C:\Windows\System32"
_vc_dlls = [
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "concrt140.dll",
]
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() not in _vc_dlls]
for _dll in _vc_dlls:
    _src = os.path.join(_system32, _dll)
    if os.path.exists(_src):
        a.binaries.append((_dll, _src, "BINARY"))

# 移除误打包的 UCRT（Windows 自带兼容版本，避免跨版本冲突）
a.binaries = [
    b
    for b in a.binaries
    if os.path.basename(b[0]).lower() != "ucrtbase.dll"
    and not os.path.basename(b[0]).lower().startswith("api-ms-win-")
    and not os.path.basename(b[0]).lower().startswith("icu")
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='教务系统管理器',
    icon='app.ico',
    version=_version_info_path,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='教务系统管理器',
)
