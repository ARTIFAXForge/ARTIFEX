"""Embedding-assisted candidate recall for the deterministic SkillResolver."""

from __future__ import annotations

from collections.abc import Sequence
from typing import AbstractSet

from artifex.ontology.skill_resolver import SkillProfile
from artifex.storage.qdrant.catalog import CatalogCorpus, CatalogSemanticIndex


class SkillSemanticCandidateProvider:
    """Retrieve pairs only; it has no authority to classify or merge Skills."""

    def __init__(self, index: CatalogSemanticIndex, *, top_k: int = 30) -> None:
        self._index = index
        self._top_k = top_k

    async def candidates(
        self,
        profiles: Sequence[SkillProfile],
        *,
        workspace_id: str,
        focus_skill_ids: AbstractSet[str] | None,
    ) -> tuple[tuple[str, str], ...]:
        # Automatic runs are triggered by import tasks and therefore have a
        # bounded focus set. A full-catalog rebuild remains an explicit offline
        # operation rather than thousands of surprise online ANN queries.
        if not focus_skill_ids:
            return ()
        profile_ids = tuple(profile.skill_id for profile in profiles)
        return await self._index.neighbor_pairs(
            corpus=CatalogCorpus.SKILL,
            workspace_id=workspace_id,
            document_ids=profile_ids,
            source_document_ids=tuple(sorted(focus_skill_ids)),
            top_k=self._top_k,
        )


__all__ = ["SkillSemanticCandidateProvider"]
