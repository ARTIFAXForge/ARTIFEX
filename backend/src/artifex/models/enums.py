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


_SKILL_CATEGORY_DISPLAY_NAMES: dict[SkillCategory, str] = {
    SkillCategory.SOFTWARE_DEVELOPMENT: "软件研发",
    SkillCategory.DATA_AI: "数据与人工智能",
    SkillCategory.DIGITAL_TOOLS: "数字化工具",
    SkillCategory.INFRASTRUCTURE_NETWORK: "基础设施与网络",
    SkillCategory.CYBERSECURITY_PRIVACY: "网络安全与隐私",
    SkillCategory.HARDWARE_AUTOMATION: "硬件与自动化",
    SkillCategory.SCIENCE_ENGINEERING: "科学与工程",
    SkillCategory.QUANTITATIVE_METHODS: "定量方法",
    SkillCategory.BUSINESS_FINANCE: "商业与财务",
    SkillCategory.SALES_MARKETING: "销售与市场",
    SkillCategory.OPERATIONS_SUPPLY_CHAIN: "运营与供应链",
    SkillCategory.SERVICE_CUSTOMER: "服务与客户",
    SkillCategory.LAW_POLICY_COMPLIANCE: "法律政策与合规",
    SkillCategory.QUALITY_SAFETY: "质量与安全",
    SkillCategory.DOMAIN_KNOWLEDGE: "行业领域知识",
    SkillCategory.DESIGN_CREATIVE: "设计与创意",
    SkillCategory.EDUCATION_TRAINING: "教育与培训",
    SkillCategory.LANGUAGE_COMMUNICATION: "语言与沟通",
    SkillCategory.INTERPERSONAL: "人际协作",
    SkillCategory.MANAGEMENT_LEADERSHIP: "管理与领导",
    SkillCategory.PHYSICAL_PRACTICAL: "体能与实操",
}


def get_skill_category_display_name(category: SkillCategory | str) -> str:
    """Return the stable Chinese display name for a skill category."""
    return _SKILL_CATEGORY_DISPLAY_NAMES[SkillCategory(category)]


__all__ = [
    "JobLevel",
    "RequirementType",
    "ReviewAction",
    "ReviewResourceType",
    "ReviewStatus",
    "SkillCategory",
    "get_skill_category_display_name",
]
