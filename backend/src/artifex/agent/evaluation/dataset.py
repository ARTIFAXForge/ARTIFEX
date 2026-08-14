"""Versioned Agent evaluation sets (append-only failures, manifest-bumped).

Layout on disk::

    <directory>/
        manifest.json   # EvalSetManifest, records name/version/case_count
        cases.jsonl     # one AgentEvalCase per line

Adding a failure sample bumps the patch version so every regression report can
be traced to exactly the eval-set version it ran against.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import TypeAdapter

from artifex.agent.evaluation.schema import (
    AgentEvalCase,
    EvalSetManifest,
    Identifier,
    utc_now,
)

_name_adapter = TypeAdapter(Identifier)


class EvalSetError(ValueError):
    """The evaluation set directory is missing or malformed."""


class AgentEvalSet:
    """A named, versioned collection of eval cases."""

    def __init__(self, manifest: EvalSetManifest, cases: list[AgentEvalCase]) -> None:
        self._manifest = manifest
        self._cases = list(cases)

    @property
    def name(self) -> str:
        return self._manifest.name

    @property
    def version(self) -> str:
        return self._manifest.version

    @property
    def case_count(self) -> int:
        return len(self._cases)

    @property
    def manifest(self) -> EvalSetManifest:
        return self._manifest

    def cases(self) -> tuple[AgentEvalCase, ...]:
        return tuple(self._cases)

    def get(self, case_id: str) -> AgentEvalCase | None:
        for case in self._cases:
            if case.case_id == case_id:
                return case
        return None

    @classmethod
    def create(
        cls,
        name: str,
        *,
        version: str = "1.0",
        source: str | None = None,
    ) -> "AgentEvalSet":
        now = utc_now()
        manifest = EvalSetManifest(
            name=_name_adapter.validate_python(name),
            version=_normalize_version(version),
            case_count=0,
            created_at=now,
            updated_at=now,
            source=source,
        )
        return cls(manifest, [])

    @classmethod
    def load(cls, directory: Path) -> "AgentEvalSet":
        manifest_path = directory / "manifest.json"
        cases_path = directory / "cases.jsonl"
        if not manifest_path.exists():
            raise EvalSetError(f"{directory} 缺少 manifest.json")
        try:
            manifest = EvalSetManifest.model_validate_json(
                manifest_path.read_text(encoding="utf-8")
            )
        except ValueError as error:
            raise EvalSetError(f"manifest.json 非法: {error}") from error
        cases: list[AgentEvalCase] = []
        if cases_path.exists():
            for line_no, raw in enumerate(
                cases_path.read_text(encoding="utf-8").splitlines(),
                start=1,
            ):
                if not raw.strip():
                    continue
                try:
                    cases.append(AgentEvalCase.model_validate_json(raw))
                except ValueError as error:
                    raise EvalSetError(
                        f"cases.jsonl 第 {line_no} 行非法: {error}"
                    ) from error
        if manifest.case_count != len(cases):
            raise EvalSetError(
                f"manifest.case_count={manifest.case_count} 与 cases.jsonl 实际 "
                f"{len(cases)} 行不一致，评测集目录损坏"
            )
        return cls(manifest, cases)

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._manifest = EvalSetManifest(
            schema_version=self._manifest.schema_version,
            name=self._manifest.name,
            version=self._manifest.version,
            case_count=self.case_count,
            created_at=self._manifest.created_at,
            updated_at=utc_now(),
            source=self._manifest.source,
        )
        (directory / "manifest.json").write_text(
            self._manifest.model_dump_json(indent=2),
            encoding="utf-8",
        )
        with (directory / "cases.jsonl").open("w", encoding="utf-8") as handle:
            for case in self._cases:
                handle.write(case.model_dump_json() + "\n")

    def add_case(self, case: AgentEvalCase) -> None:
        """Append one case and bump the patch version (失败样本回流)."""
        if self.get(case.case_id) is not None:
            raise EvalSetError(f"case_id 已存在: {case.case_id}")
        self._cases.append(case)
        self._manifest = EvalSetManifest(
            schema_version=self._manifest.schema_version,
            name=self._manifest.name,
            version=_bump_patch(self._manifest.version),
            case_count=self.case_count,
            created_at=self._manifest.created_at,
            updated_at=utc_now(),
            source=self._manifest.source,
        )

    def add_cases(self, cases: list[AgentEvalCase]) -> int:
        added = 0
        for case in cases:
            if self.get(case.case_id) is None:
                self.add_case(case)
                added += 1
        return added


def _normalize_version(version: str) -> str:
    parts = version.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        raise EvalSetError(f"version 必须是数字点分: {version!r}")
    return ".".join(parts[:3])


def _bump_patch(version: str) -> str:
    parts = _normalize_version(version).split(".")
    while len(parts) < 3:
        parts.append("0")
    parts[2] = str(int(parts[2]) + 1)
    return ".".join(parts)


__all__ = ["AgentEvalSet", "EvalSetError"]
