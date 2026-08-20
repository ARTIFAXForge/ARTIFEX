from artifex.evaluation.similarity import jaccard_similarity


def test_jaccard_similarity_handles_overlap_and_empty_sets() -> None:
    assert jaccard_similarity(set(), set()) == 1.0
    assert jaccard_similarity({"python"}, set()) == 0.0
    assert jaccard_similarity({"python", "sql"}, {"python", "java"}) == (1 / 3)
