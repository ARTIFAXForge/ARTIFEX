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
