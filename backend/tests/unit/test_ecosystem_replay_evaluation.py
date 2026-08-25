from tools.evaluate_hybrid_capability_evolution import _evaluate_once


def test_curated_hybrid_replay_acceptance_contract() -> None:
    report = _evaluate_once()

    assert report["acceptance_passed"] is True
    assert report["metrics"]["old_publishable_count"] == 0
    assert report["metrics"]["new_publishable_count"] == 19
    assert report["metrics"]["forbidden_false_positive_count"] == 0
    assert report["sparse_jd_case"] == {
        "role": "MLOps Engineer",
        "jd_posting_count": 6,
        "jd_company_count": 3,
        "jd_source_count": 1,
        "old_ready": True,
        "new_ready": True,
        "new_capability": "cap_model_serving_operations",
        "publishable": True,
    }
    assert report["temporal_replay"]["quiet_scan_lifecycle"] == [
        "declining",
        "obsolete",
    ]
