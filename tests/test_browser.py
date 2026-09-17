"""浏览器登录模块中纯逻辑部分的单元测试。"""

from __future__ import annotations

import unittest

from app.browser import DEFAULT_LOGIN_URL, SYSTEM_URLS, is_login_page_url


class BrowserHelpersTest(unittest.TestCase):
    def test_is_login_page_url(self) -> None:
        self.assertTrue(
            is_login_page_url(
                "http://jwxt.synu.edu.cn/jwglxt/xtgl/login_slogin.html"
            )
        )
        self.assertFalse(
            is_login_page_url(
                "http://jwxt.synu.edu.cn/jwglxt/xtgl/index_initMenu.html"
            )
        )

    def test_default_url_is_preset(self) -> None:
        urls = [url for _label, url in SYSTEM_URLS]
        self.assertIn(DEFAULT_LOGIN_URL, urls)

    def test_presets_are_login_pages(self) -> None:
        for _label, url in SYSTEM_URLS:
            self.assertTrue(is_login_page_url(url), url)


if __name__ == "__main__":
    unittest.main()
