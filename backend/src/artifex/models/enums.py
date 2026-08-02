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
    SOFTWARE_DEVELOPMENT = "software_development"
    DATA_AI = "data_ai"
    DIGITAL_TOOLS = "digital_tools"
    INFRASTRUCTURE_NETWORK = "infrastructure_network"
    CYBERSECURITY_PRIVACY = "cybersecurity_privacy"
    HARDWARE_AUTOMATION = "hardware_automation"
    SCIENCE_ENGINEERING = "science_engineering"
    QUANTITATIVE_METHODS = "quantitative_methods"
    BUSINESS_FINANCE = "business_finance"
    SALES_MARKETING = "sales_marketing"
    OPERATIONS_SUPPLY_CHAIN = "operations_supply_chain"
    SERVICE_CUSTOMER = "service_customer"
    LAW_POLICY_COMPLIANCE = "law_policy_compliance"
    QUALITY_SAFETY = "quality_safety"
    DOMAIN_KNOWLEDGE = "domain_knowledge"
    DESIGN_CREATIVE = "design_creative"
    EDUCATION_TRAINING = "education_training"
    LANGUAGE_COMMUNICATION = "language_communication"
    INTERPERSONAL = "interpersonal"
    MANAGEMENT_LEADERSHIP = "management_leadership"
    PHYSICAL_PRACTICAL = "physical_practical"


__all__ = [
    "JobField",
    "JobLevel",
    "RequirementType",
    "ReviewAction",
    "ReviewResourceType",
    "ReviewStatus",
    "SkillCategory",
]
