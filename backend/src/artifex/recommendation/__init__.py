"""Recommendation components."""

from artifex.recommendation.service import (
    CreateLearningPathCommand,
    CreateRecommendationCommand,
    GetLearningPathQuery,
    GetRecommendationQuery,
    LearningPathResult,
    LearningPathStepResult,
    RecommendationItemResult,
    RecommendationResult,
    RecommendationService,
    TargetJobMismatchError,
)

__all__ = [
    "CreateLearningPathCommand",
    "CreateRecommendationCommand",
    "GetLearningPathQuery",
    "GetRecommendationQuery",
    "LearningPathResult",
    "LearningPathStepResult",
    "RecommendationItemResult",
    "RecommendationResult",
    "RecommendationService",
    "TargetJobMismatchError",
]
