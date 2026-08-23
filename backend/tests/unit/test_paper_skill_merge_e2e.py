from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
import run_paper_skill_merge_e2e as paper_e2e  # noqa: E402

from artifex.ontology.skill_resolver import SkillObservation, SkillProfile


def test_skill_snapshot_round_trip_preserves_profiles(tmp_path: Path) -> None:
    profiles = (
        SkillProfile(
            skill_id="skill-1",
            name="Python",
            normalized_name="python",
            category="software_development",
            status="published",
            aliases=("Python 3",),
            observations=(
                SkillObservation(
                    job_version_id="job-version-1",
                    field_name="description",
                    title="Python developer",
                    evidence_ids=frozenset({"evidence-1"}),
                ),
            ),
        ),
    )
    path = tmp_path / "skills.json"

    paper_e2e._write_skill_snapshot(
        path,
        profiles,
        source={"mode": "test", "task_id": "task-1"},
        focus_skill_ids=frozenset({"skill-1"}),
    )

    loaded = paper_e2e._load_skill_snapshot(path)
    assert len(loaded) == 1
    assert loaded[0].skill_id == profiles[0].skill_id
    assert loaded[0].name == profiles[0].name
    assert loaded[0].normalized_name == profiles[0].normalized_name
    assert loaded[0].category == profiles[0].category
    assert loaded[0].status == profiles[0].status
    assert loaded[0].aliases == profiles[0].aliases
    assert loaded[0].observations == profiles[0].observations
    assert paper_e2e._load_snapshot_focus_skill_ids(path, loaded) == {
        "skill-1"
    }


def test_focused_pairs_include_new_old_and_new_new_but_skip_old_old() -> None:
    profiles = tuple(
        SkillProfile(
            skill_id=f"skill-{index}",
            name=f"Skill {index}",
            normalized_name=f"skill {index}",
            category="science_engineering",
            status="draft",
        )
        for index in range(4)
    )

    pairs = paper_e2e._focused_index_pairs(
        profiles,
        frozenset({"skill-2", "skill-3"}),
    )

    assert pairs == [(0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]


def test_complete_link_groups_do_not_bridge_unchecked_old_skills() -> None:
    skill_ids = {"skill-new", "skill-old-a", "skill-old-b"}

    incomplete = paper_e2e._complete_link_groups(
        skill_ids,
        [
            ("skill-new", "skill-old-a"),
            ("skill-new", "skill-old-b"),
        ],
    )
    complete = paper_e2e._complete_link_groups(
        skill_ids,
        [
            ("skill-new", "skill-old-a"),
            ("skill-new", "skill-old-b"),
            ("skill-old-a", "skill-old-b"),
        ],
    )

    assert incomplete == (("skill-new", "skill-old-a"),)
    assert complete == (("skill-new", "skill-old-a", "skill-old-b"),)


def test_incremental_gsm_top_n_is_ranked_only_for_focus_skills() -> None:
    pairs = [
        SimpleNamespace(left=0, right=2),
        SimpleNamespace(left=0, right=3),
        SimpleNamespace(left=1, right=2),
        SimpleNamespace(left=1, right=3),
        SimpleNamespace(left=2, right=3),
    ]

    retained = paper_e2e._prune_gsm_pairs(
        SimpleNamespace(),
        pairs,
        [0.9, 0.7, 0.8, 0.6, 0.1],
        4,
        1,
        0.5,
        "topn",
        focus_indexes=frozenset({2, 3}),
    )

    assert retained == {0, 1}


def test_parse_args_accepts_snapshot_pipeline_and_reuse_modes(tmp_path: Path) -> None:
    snapshot = tmp_path / "skills.json"
    output = tmp_path / "snapshot.json"
    options, pipeline_args = paper_e2e._parse_args(
        [
            "--esco-csv",
            str(tmp_path / "skills_en.csv"),
            "--model-path",
            str(tmp_path / "e5-large-v2"),
            "--skill-snapshot-output",
            str(output),
            "pipeline",
            "--input",
            "jobs.jsonl",
        ]
    )
    assert options.skill_snapshot_output == output.resolve()
    assert options.skill_snapshot is None
    assert pipeline_args == ["pipeline", "--input", "jobs.jsonl"]

    reuse_options, reuse_args = paper_e2e._parse_args(
        [
            "--esco-csv",
            str(tmp_path / "skills_en.csv"),
            "--model-path",
            str(tmp_path / "e5-large-v2"),
            "--skill-snapshot",
            str(snapshot),
            "reuse",
        ]
    )
    assert reuse_options.skill_snapshot == snapshot.resolve()
    assert reuse_args == ["reuse"]
