"""「关闭全部会话」确认文案的测试。"""

from __future__ import annotations

from app.ui.main_window import close_all_prompt


def test_prompt_without_running_tasks() -> None:
    text, warned = close_all_prompt(3, 0)
    assert text == "将关闭 3 个会话并清除 Cookie，账号会保留。"
    assert warned is False
    assert "正在运行任务" not in text


def test_prompt_lists_busy_count() -> None:
    text, warned = close_all_prompt(3, 2)
    assert warned is True
    assert text.startswith("将关闭 3 个会话并清除 Cookie，账号会保留。")
    assert "其中 2 个正在运行任务，关闭会同时停止。" in text


def test_prompt_single_session() -> None:
    text, warned = close_all_prompt(1, 0)
    assert "将关闭 1 个会话并清除 Cookie" in text
    assert "账号会保留" in text
    assert warned is False


def test_prompt_counts_are_independent() -> None:
    text, warned = close_all_prompt(5, 5)
    assert warned is True
    assert "将关闭 5 个会话" in text
    assert "其中 5 个正在运行任务" in text
