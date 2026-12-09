"""与浏览器无关的纯逻辑单元测试。"""

from __future__ import annotations

import unittest

from app.web import (
    DEFAULT_LOGIN_URL,
    SYSTEM_URLS,
    evaluation_url,
    external_login_url,
    is_login_page_url,
    standard_user_agent,
    timetable_url,
)


class WebHelpersTest(unittest.TestCase):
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

    def test_timetable_url_uses_same_host(self) -> None:
        url = timetable_url("http://192.168.186.200/jwglxt/xtgl/login_slogin.html")
        self.assertEqual(
            url,
            "http://192.168.186.200/jwglxt/kbcx/xskbcx_cxXskbcxIndex.html"
            "?gnmkdm=N2151&layout=default",
        )

    def test_external_login_url_trims_and_falls_back(self) -> None:
        self.assertEqual(external_login_url("  "), DEFAULT_LOGIN_URL)
        self.assertEqual(
            external_login_url("  http://192.168.186.200/jwglxt/login  "),
            "http://192.168.186.200/jwglxt/login",
        )

    def test_standard_user_agent_removes_qt_token(self) -> None:
        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) QtWebEngine/6.9.0 Chrome/130.0.0.0 Safari/537.36"
        )
        self.assertEqual(
            standard_user_agent(ua),
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        )
        self.assertEqual(standard_user_agent("Chrome/130.0.0.0"), "Chrome/130.0.0.0")

    def test_evaluation_url_uses_same_host(self) -> None:
        url = evaluation_url("http://192.168.186.200/jwglxt/xtgl/login_slogin.html")
        self.assertEqual(
            url,
            "http://192.168.186.200/jwglxt/xspjgl/xspj_cxXspjIndex.html"
            "?doType=details&gnmkdm=N401605&layout=default",
        )


if __name__ == "__main__":
    unittest.main()
