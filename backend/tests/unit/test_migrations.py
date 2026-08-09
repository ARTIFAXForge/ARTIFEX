from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


ROOT = Path(__file__).resolve().parents[3]


def test_migration_graph_has_one_ordered_head() -> None:
    config = Config(ROOT / "backend" / "alembic.ini")
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["20260809_0027"]
    assert script.get_revision("20260809_0027").down_revision == "20260809_0026"
    assert script.get_revision("20260809_0026").down_revision == "20260808_0025"
    assert script.get_revision("20260808_0025").down_revision == "20260808_0024"
    assert script.get_revision("20260808_0024").down_revision == "20260807_0023"
    assert script.get_revision("20260807_0023").down_revision == "20260805_0022"
    assert script.get_revision("20260721_0010").down_revision == "20260720_0009"
    assert script.get_revision("20260721_0011").down_revision == "20260721_0010"
    assert script.get_revision("20260722_0012").down_revision == "20260721_0011"
    assert script.get_revision("20260730_0015").down_revision == "20260727_0014"
    assert script.get_revision("20260730_0016").down_revision == "20260730_0015"
    assert script.get_revision("20260801_0017").down_revision == "20260730_0016"
    assert script.get_revision("20260803_0018").down_revision == "20260801_0017"
    assert script.get_revision("20260727_0014").down_revision == "20260722_0012"


def test_workspace_scope_downgrade_guard_runs_before_schema_changes() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260807_0023_create_identity_workspace_rbac.py"
    )
    source = path.read_text(encoding="utf-8")
    downgrade = source[source.index("def downgrade()") :]

    assert downgrade.index("has_non_default_workspace") < downgrade.index(
        'op.drop_index("uq_jobs_concept_normalized_name"'
    )
    assert "不能降级 20260807_0023" in downgrade
