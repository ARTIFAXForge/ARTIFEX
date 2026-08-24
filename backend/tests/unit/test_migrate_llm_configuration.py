from __future__ import annotations

import runpy
from pathlib import Path

from artifex.core.llm_config import load_llm_catalog


MIGRATOR = Path(__file__).resolve().parents[2] / "tools" / "migrate_llm_configuration.py"


def test_migrates_legacy_env_into_open_code_shaped_catalog(tmp_path: Path) -> None:
    migration = runpy.run_path(str(MIGRATOR))
    prefix = "LLM"
    source = tmp_path / "legacy.env"
    target = tmp_path / "new.env"
    catalog_path = tmp_path / "llm.json"
    secret = "test-literal-key"
    source.write_text(
        "\n".join(
            (
                f"ARTIFEX_{prefix}_BASE_URL=https://gateway.example/v1",
                f"ARTIFEX_{prefix}_API_KEY={secret}",
                f"ARTIFEX_{prefix}_MODEL=upstream-code",
                "ARTIFEX_POSTGRES_DB=artifex",
            )
        )
        + "\n",
        encoding="utf-8",
    )

    profiles = migration["_legacy_profiles"](migration["_read_env"](source))
    catalog = migration["_catalog_from_profiles"](profiles)
    migration["_write_json_secret"](catalog_path, catalog)
    migration["_write_migrated_env"](
        source=source,
        target=target,
        config_path=catalog_path,
    )

    assert "provider" in catalog
    assert "providers" not in catalog
    assert next(iter(catalog["provider"].values()))["npm"] == (
        "@ai-sdk/openai-compatible"
    )
    assert load_llm_catalog(catalog_path).resolve("default").model == "upstream-code"
    rewritten_env = target.read_text(encoding="utf-8")
    assert secret not in rewritten_env
    assert "ARTIFEX_LLM_CONFIG_FILE=" in rewritten_env
    assert "ARTIFEX_LLM_JOB_EXTRACTION_PROFILE=job" in rewritten_env
    assert "ARTIFEX_POSTGRES_DB=artifex" in rewritten_env
