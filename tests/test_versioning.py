"""版本号解析、版本资源与版本记录一致性的单元测试。"""

from __future__ import annotations

import unittest
from pathlib import Path

from app import meta
from app.versioning import parse_version, render_version_info, windows_version

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class VersioningTest(unittest.TestCase):
    def test_current_version_is_semver(self) -> None:
        major, minor, patch = parse_version(meta.APP_VERSION)
        self.assertGreaterEqual(major, 1)
        self.assertGreaterEqual(minor, 0)
        self.assertGreaterEqual(patch, 0)

    def test_parse_version_accepts_prerelease_suffix(self) -> None:
        self.assertEqual(parse_version("1.2.3"), (1, 2, 3))
        self.assertEqual(parse_version("1.2.3-rc.1"), (1, 2, 3))
        self.assertEqual(parse_version("1.2.3+build.5"), (1, 2, 3))

    def test_parse_version_rejects_invalid(self) -> None:
        for invalid in ("1.0", "v1.0.0", "1.0.0.0", "1.a.0", ""):
            with self.assertRaises(ValueError):
                parse_version(invalid)

    def test_windows_version_has_four_parts(self) -> None:
        self.assertEqual(windows_version("1.0.0"), (1, 0, 0, 0))
        self.assertEqual(windows_version("2.3.4"), (2, 3, 4, 0))

    def test_render_version_info_uses_current_metadata(self) -> None:
        text = render_version_info()
        major, minor, patch, build = windows_version(meta.APP_VERSION)
        self.assertIn(f"filevers=({major}, {minor}, {patch}, {build})", text)
        self.assertIn(f"StringStruct('FileVersion', '{meta.APP_VERSION}')", text)
        self.assertIn(f"StringStruct('ProductVersion', '{meta.APP_VERSION}')", text)
        self.assertIn(f"StringStruct('ProductName', '{meta.APP_NAME}')", text)
        self.assertIn(f"StringStruct('CompanyName', '{meta.DEVELOPER}')", text)

    def test_changelog_documents_current_version(self) -> None:
        changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{meta.APP_VERSION}]", changelog)


if __name__ == "__main__":
    unittest.main()
