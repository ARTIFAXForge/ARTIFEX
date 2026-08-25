from artifex.rag.sparse_query import SparseQueryNormalizer


def test_normalizer_extracts_primary_and_context_terms() -> None:
    result = SparseQueryNormalizer().normalize("\u54ea\u4e9b Evidence \u8868\u660e AI Agent Engineer \u9700\u8981 Python\uff1f")

    assert "Python" in result.primary_terms
    assert "AI Agent" in result.context_terms
    assert "Engineer" in result.context_terms
    assert "\u54ea\u4e9b" not in result.all_terms
    assert "Evidence" not in result.all_terms


def test_normalizer_preserves_multiword_technical_terms() -> None:
    result = SparseQueryNormalizer().normalize("\u54ea\u4e9b Evidence \u8868\u660e\u4f1a\u4f7f\u7528 Semantic Kernel\uff1f")

    assert "Semantic Kernel" in result.primary_terms
    assert "\u4f1a\u4f7f\u7528" not in result.all_terms


def test_normalizer_keeps_chinese_technical_phrases() -> None:
    result = SparseQueryNormalizer().normalize("\u54ea\u4e9b Evidence \u8868\u660e\u9700\u8981\u90e8\u7f72\u548c\u5de5\u7a0b\u5316\u80fd\u529b\uff1f")

    assert "\u90e8\u7f72" in result.primary_terms
    assert "\u5de5\u7a0b\u5316\u80fd\u529b" in result.primary_terms


def test_normalizer_adds_deterministic_rag_alias() -> None:
    result = SparseQueryNormalizer().normalize("\u68c0\u7d22\u589e\u5f3a")

    assert "\u68c0\u7d22\u589e\u5f3a" in result.primary_terms
    assert "RAG" in result.primary_terms


def test_normalizer_does_not_fallback_for_supported_query() -> None:
    result = SparseQueryNormalizer().normalize("What evidence requires Python?")

    assert not result.normalizer_fallback
    assert "Python" in result.primary_terms
