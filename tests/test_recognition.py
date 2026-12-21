"""智能识别规则测试。"""

from __future__ import annotations

import unittest

from app.recognition import (
    detect_account_info,
    is_valid_password,
    password_checks,
    valid_student_id,
)


class PasswordRulesTest(unittest.TestCase):
    def test_valid_password(self) -> None:
        self.assertTrue(is_valid_password("Abc@1234"))
        self.assertEqual(
            password_checks("Abc@1234"),
            {"upper": True, "lower": True, "digit": True, "special": True, "length": True},
        )

    def test_exclamation_width(self) -> None:
        for mark in ("！", "!"):
            password = "Abc1234" + mark
            self.assertTrue(password_checks(password)["special"])
            self.assertTrue(is_valid_password(password))
            self.assertEqual(detect_account_info("20240004 " + password + " abc12345").password, password)
            self.assertFalse(is_valid_password("abc1234" + mark))
        self.assertFalse(password_checks("Abc1234中")["special"])

    def test_missing_requirements(self) -> None:
        checks = password_checks("abc12345")
        self.assertFalse(checks["upper"])
        self.assertFalse(checks["special"])
        self.assertTrue(checks["lower"])
        self.assertTrue(checks["digit"])
        self.assertTrue(checks["length"])
        self.assertFalse(is_valid_password("Abc1234"))
        self.assertFalse(is_valid_password("Abc@123"))

    def test_student_id(self) -> None:
        self.assertTrue(valid_student_id("20240004"))
        self.assertFalse(valid_student_id("2417604"))
        self.assertFalse(valid_student_id("202400045"))
        self.assertFalse(valid_student_id("2417604a"))


class DetectAccountTest(unittest.TestCase):
    def test_labeled_text(self) -> None:
        info = detect_account_info("学号：20240004\n密码：Xy7#kLm9\n姓名：张三")
        self.assertEqual(info.student_id, "20240004")
        self.assertEqual(info.password, "Xy7#kLm9")
        self.assertEqual(info.nickname, "张三")

    def test_plain_text(self) -> None:
        info = detect_account_info("20240004 Abc@1234")
        self.assertEqual(info.student_id, "20240004")
        self.assertEqual(info.password, "Abc@1234")
        self.assertEqual(info.nickname, "")

    def test_leading_name(self) -> None:
        info = detect_account_info("张小明 20240004 Qwer!234")
        self.assertEqual(info.student_id, "20240004")
        self.assertEqual(info.password, "Qwer!234")
        self.assertEqual(info.nickname, "张小明")

    def test_noisy_text_prefers_label(self) -> None:
        info = detect_account_info(
            "班级编号 20261234，学号 20240004，登录密码：Abc@123456，姓名：李四"
        )
        self.assertEqual(info.student_id, "20240004")
        self.assertEqual(info.password, "Abc@123456")
        self.assertEqual(info.nickname, "李四")

    def test_weak_password_is_still_detected(self) -> None:
        info = detect_account_info("20240004 abc12345")
        self.assertEqual(info.student_id, "20240004")
        self.assertEqual(info.password, "abc12345")
        self.assertFalse(is_valid_password(info.password))

    def test_empty_text(self) -> None:
        info = detect_account_info("")
        self.assertEqual(info.student_id, "")
        self.assertEqual(info.password, "")
        self.assertEqual(info.nickname, "")


if __name__ == "__main__":
    unittest.main()
