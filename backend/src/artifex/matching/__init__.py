"""Matching and ranking components."""

from artifex.matching.service import (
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
    ResumeNotFoundError,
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
    "ResumeNotFoundError",
]
