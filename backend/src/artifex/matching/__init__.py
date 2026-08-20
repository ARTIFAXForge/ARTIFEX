"""Matching and ranking components."""

from artifex.matching.service import (
    AdvantageSkillDetail,
    CandidateSkillInput,
    CandidateSkillNotFoundError,
    CreateMatchCommand,
    GetMatchDetailQuery,
    JobNotFoundError,
    InvalidCandidateSourceError,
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
    "CandidateSkillNotFoundError",
    "CreateMatchCommand",
    "GetMatchDetailQuery",
    "JobNotFoundError",
    "InvalidCandidateSourceError",
    "ListMatchesQuery",
    "MatchedSkillDetail",
    "MatchDetailResult",
    "MatchingService",
    "MatchListItemResult",
    "MatchNotFoundError",
    "MissingSkillDetail",
    "ResumeNotFoundError",
]
