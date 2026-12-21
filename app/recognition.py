"""账号信息的智能识别规则。

规则（按已确认的方案）：
- 学号：优先“学号/账号/用户名”标签后的 8 位数字，其次开头，最后第一个独立 8 位数字。
- 密码：优先“密码/登录密码/初始密码”标签后的字符；没有标签时取符合复杂度要求的 token。
- 密码要求：至少 8 位，同时包含大写、小写、数字和特殊字符（英文符号或全角！）。
- 昵称：优先“姓名/昵称/名字”标签；其次开头 2–4 个中文字符；允许为空。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_PASSWORD_LENGTH = 8
SPECIAL_CHARS = set("!！@#$%^&*()_+-=[]{};':\"\\|,.<>/?~`")

_SPECIAL_SET = SPECIAL_CHARS
_STOP_NICKNAMES = {"学号", "账号", "密码", "姓名", "昵称", "名字", "班级", "专业", "登录"}


@dataclass(frozen=True)
class RecognizedAccount:
    student_id: str = ""
    password: str = ""
    nickname: str = ""
    id_start: int = -1
    password_start: int = -1
    nickname_start: int = -1


def valid_student_id(value: str) -> bool:
    """学号必须是 8 位纯数字。"""
    return bool(re.fullmatch(r"\d{8}", value or ""))


def password_checks(password: str) -> dict[str, bool]:
    """返回密码各项要求是否满足。"""
    return {
        "upper": bool(re.search(r"[A-Z]", password)),
        "lower": bool(re.search(r"[a-z]", password)),
        "digit": bool(re.search(r"\d", password)),
        "special": any(char in _SPECIAL_SET for char in password),
        "length": len(password) >= MIN_PASSWORD_LENGTH,
    }


def is_valid_password(password: str) -> bool:
    return all(password_checks(password).values())


def _clean_token(token: str) -> str:
    return re.sub(r"^[：:，,。；;、=]+|[：:，,。；;、=]+$", "", token or "").strip()


def _token_with_position(raw: str, start: int) -> tuple[str, int]:
    cleaned = _clean_token(raw)
    if not cleaned:
        return "", -1
    offset = raw.find(cleaned)
    return cleaned, start + max(0, offset)


def detect_account_info(text: str) -> RecognizedAccount:
    """从一段文字中识别学号、密码和可选昵称。"""
    text = text or ""

    id_match = re.search(
        r"(?:学号|账号|用户名|student\s*id|id)\s*[:：=]?\s*(\d{8})(?!\d)",
        text,
        re.IGNORECASE,
    )
    if id_match is None:
        id_match = re.search(r"^\s*(\d{8})(?!\d)", text)
    if id_match is None:
        id_match = re.search(r"(?<!\d)(\d{8})(?!\d)", text)

    student_id = id_match.group(1) if id_match else ""
    id_start = id_match.start(1) if id_match else -1

    password = ""
    password_start = -1
    pwd_label = re.search(
        r"(?:密码|登录密码|初始密码|pwd|password)\s*[:：=]?\s*([^\s，。；、,;]+)",
        text,
        re.IGNORECASE,
    )
    if pwd_label is not None:
        password, password_start = _token_with_position(
            pwd_label.group(1), pwd_label.start(1)
        )

    if not password:
        tokens: list[tuple[str, int]] = []
        for match in re.finditer(r"[^\s，。；、,;]+", text):
            token, position = _token_with_position(match.group(), match.start())
            if token:
                tokens.append((token, position))

        strong = [(token, position) for token, position in tokens if is_valid_password(token)]
        if strong:
            password, password_start = strong[-1]
        else:
            candidates = [
                (token, position)
                for token, position in tokens
                if token != student_id and re.search(r"[A-Za-z]", token) and len(token) >= 6
            ]
            if candidates:
                password, password_start = candidates[-1]

    nickname = ""
    nickname_start = -1
    name_label = re.search(
        r"(?:姓名|昵称|名字|name)\s*[:：=]?\s*"
        r"([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9]{1,15})",
        text,
        re.IGNORECASE,
    )
    if name_label is not None:
        nickname = name_label.group(1)
        nickname_start = name_label.start(1)
    else:
        leading = re.match(r"^\s*([\u4e00-\u9fa5]{2,4})(?=\s|\d)", text)
        if leading is not None and leading.group(1) not in _STOP_NICKNAMES:
            nickname = leading.group(1)
            nickname_start = leading.start(1)

    return RecognizedAccount(
        student_id=student_id,
        password=password,
        nickname=nickname,
        id_start=id_start,
        password_start=password_start,
        nickname_start=nickname_start,
    )
