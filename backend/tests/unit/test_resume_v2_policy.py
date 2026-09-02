from datetime import date

from artifex.extraction.resume_v2 import (
    calculate_eligible_experience_months,
    classify_experience_block,
    select_grounded_evidence,
)


def test_classifies_work_and_non_work_blocks_without_jd_policy():
    assert classify_experience_block({"type": "internship", "title": "开发实习"}) == "internship"
    assert classify_experience_block({"section": "科研经历", "title": "研究项目"}) == "project"
    assert classify_experience_block({"title": "学生会部长"}) == "student_activity"


def test_merges_only_eligible_work_intervals():
    experiences = [
        {"type": "internship", "start": "2024.01", "end": "2024.06"},
        {"type": "employment", "start": "2024.05", "end": "2024.08"},
        {"type": "research", "start": "2023.01", "end": "2024.12"},
    ]
    assert calculate_eligible_experience_months(experiences, today=date(2025, 1, 1)) == 8


def test_evidence_is_bounded_to_the_same_block():
    entity = {"evidence_segment_ids": ["seg_aaaaaaaaaaaaaaaa", "seg_bbbbbbbbbbbbbbbb"]}
    assert select_grounded_evidence(
        entity,
        valid_segment_ids={"seg_aaaaaaaaaaaaaaaa", "seg_bbbbbbbbbbbbbbbb"},
        block_segment_ids={"seg_aaaaaaaaaaaaaaaa"},
    ) == ["seg_aaaaaaaaaaaaaaaa"]
