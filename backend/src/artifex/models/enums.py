from enum import StrEnum


class JobField(StrEnum):
    ARTIFICIAL_INTELLIGENCE = "artificial_intelligence"
    BIG_DATA = "big_data"
    INTELLIGENT_SYSTEM = "intelligent_system"
    IOT = "iot"
    CLOUD_COMPUTING = "cloud_computing"
    SOFTWARE_ENGINEERING = "software_engineering"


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


class ReviewResourceType(StrEnum):
    JOB_VERSION = "job_version"
    SKILL = "skill"
    OCCUPATION_FIELD = "occupation_field"


class ReviewAction(StrEnum):
    SUBMIT = "submit"
    APPROVE = "approve"
    REJECT = "reject"
    WITHDRAW = "withdraw"
    PUBLISH = "publish"
    ARCHIVE = "archive"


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
    "JobField",
    "JobLevel",
    "RequirementType",
    "ReviewAction",
    "ReviewResourceType",
    "ReviewStatus",
    "SkillCategory",
]
