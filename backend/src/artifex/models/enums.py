from enum import StrEnum


class JobLevel(StrEnum):
    INTERN = "intern"
    JUNIOR = "junior"
    INTERMEDIATE = "intermediate"
    SENIOR = "senior"
    EXPERT = "expert"


class RequirementType(StrEnum):
    REQUIRED = "required"
    PREFERRED = "preferred"


class ReviewStatus(StrEnum):
    DRAFT = "draft"
    NEEDS_REVIEW = "needs_review"
    PUBLISHED = "published"
    ARCHIVED = "archived"
    APPROVED = "approved"
    REJECTED = "rejected"


class SkillCategory(StrEnum):
    PROGRAMMING_LANGUAGE = "programming_language"
    FRAMEWORK = "framework"
    DATABASE = "database"
    CLOUD_NATIVE = "cloud_native"
    AI_FOUNDATION = "ai_foundation"
    AI_APPLICATION = "ai_application"
    DATA_ENGINEERING = "data_engineering"
    IOT = "iot"
    ENGINEERING_PRACTICE = "engineering_practice"
    SOFT_SKILL = "soft_skill"


__all__ = [
    "JobLevel",
    "RequirementType",
    "ReviewStatus",
    "SkillCategory",
]
