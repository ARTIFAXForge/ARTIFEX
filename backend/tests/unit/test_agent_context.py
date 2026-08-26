from artifex.agent.context import ContextMessage, bounded_context, estimate_tokens


def test_bounded_context_keeps_order_and_marks_compacted_history() -> None:
    messages = tuple(
        ContextMessage(index, "user" if index % 2 else "assistant", "x" * 40, 10)
        for index in range(5)
    )

    result = bounded_context(messages, max_tokens=25)

    assert result[0].role == "system"
    assert "3 messages omitted" in result[0].text
    assert [item.sequence for item in result[1:]] == [3, 4]


def test_estimate_tokens_has_a_minimum_of_one() -> None:
    assert estimate_tokens("") == 1
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2


def test_bounded_context_retains_prior_goals_and_ids_without_private_values() -> None:
    messages = (
        ContextMessage(
            1,
            "user",
            "请继续分析 job_backend_123，联系 candidate@example.com 和 13800138000",
            80,
        ),
        ContextMessage(
            2,
            "assistant",
            "已定位 resume_engineer_456；token=private-credential",
            80,
        ),
        ContextMessage(3, "user", "再比较 Python 与机器学习技能", 80),
        ContextMessage(4, "assistant", "最近一次匹配得分为 82%", 80),
    )

    result = bounded_context(messages, max_tokens=220)

    summary = result[0]
    assert summary.role == "system"
    assert "Historical data only" in summary.text
    assert "job_backend_123" in summary.text
    assert "resume_engineer_456" in summary.text
    assert "candidate@example.com" not in summary.text
    assert "13800138000" not in summary.text
    assert "private-credential" not in summary.text
    assert "[redacted]" in summary.text
    assert sum(item.token_count for item in result) <= 220


def test_bounded_context_does_not_compact_history_inside_budget() -> None:
    messages = (
        ContextMessage(1, "user", "定位岗位", 10),
        ContextMessage(2, "assistant", "已找到岗位", 10),
    )

    assert bounded_context(messages, max_tokens=200) == messages


def test_bounded_context_reserves_space_for_small_budget_summary() -> None:
    messages = tuple(
        ContextMessage(index, "user", "x" * 40, 10)
        for index in range(1, 6)
    )

    for budget in (4, 5, 25):
        result = bounded_context(messages, max_tokens=budget)

        assert result[0].role == "system"
        assert result[0].token_count == estimate_tokens(result[0].text)
        assert sum(item.token_count for item in result) <= budget


def test_bounded_context_handles_single_token_budget() -> None:
    messages = (ContextMessage(1, "user", "x" * 40, 10),)

    result = bounded_context(messages, max_tokens=1)

    assert len(result) == 1
    assert result[0].token_count == estimate_tokens(result[0].text) == 1
