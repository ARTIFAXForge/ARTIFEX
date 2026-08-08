"""Matching and ranking components."""

from artifex.matching.service import (
    ResumeNotFoundError,
    AdvantageSkillDetail,
    CandidateSkillInput,
    CreateMatchCommand,
    GetMatchDetailQuery,
    JobNotFoundError,
    ListMatchesQuery,
    MatchedSkillDetail,
    MatchDetailResult,
    MatchingService,
    MatchListItemResult,
    MatchNotFoundError,
    MissingSkillDetail,
)

__all__ = [
    "AdvantageSkillDetail",
    "CandidateSkillInput",
    "CreateMatchCommand",
    "GetMatchDetailQuery",
    "JobNotFoundError",
    "ListMatchesQuery",
    "MatchedSkillDetail",
    "MatchDetailResult",
    "MatchingService",
    "MatchListItemResult",
    "MatchNotFoundError",
    "MissingSkillDetail",
]
