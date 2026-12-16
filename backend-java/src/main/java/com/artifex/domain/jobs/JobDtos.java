package com.artifex.domain.jobs;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;

public final class JobDtos {

    private JobDtos() {}

    public static final Map<String, String> SKILL_CATEGORY_DISPLAY_NAMES = Map.ofEntries(
            Map.entry("software_development", "软件研发"),
            Map.entry("data_ai", "数据与人工智能"),
            Map.entry("digital_tools", "数字化工具"),
            Map.entry("infrastructure_network", "基础设施与网络"),
            Map.entry("cybersecurity_privacy", "网络安全与隐私"),
            Map.entry("hardware_automation", "硬件与自动化"),
            Map.entry("science_engineering", "科学与工程"),
            Map.entry("quantitative_methods", "定量方法"),
            Map.entry("business_finance", "商业与财务"),
            Map.entry("sales_marketing", "销售与市场"),
            Map.entry("operations_supply_chain", "运营与供应链"),
            Map.entry("service_customer", "服务与客户"),
            Map.entry("law_policy_compliance", "法律政策与合规"),
            Map.entry("quality_safety", "质量与安全"),
            Map.entry("domain_knowledge", "行业领域知识"),
            Map.entry("design_creative", "设计与创意"),
            Map.entry("education_training", "教育与培训"),
            Map.entry("language_communication", "语言与沟通"),
            Map.entry("interpersonal", "人际协作"),
            Map.entry("management_leadership", "管理与领导"),
            Map.entry("physical_practical", "体能与实操")
    );

    public static String categoryDisplayName(String category) {
        return SKILL_CATEGORY_DISPLAY_NAMES.getOrDefault(category, category);
    }

    public record JobSummary(
            String jobId,
            String jobNumber,
            String note,
            String jobName,
            String normalizedName,
            String field,
            String level,
            String status,
            BigDecimal confidence,
            Instant publishedAt,
            Instant updatedAt
    ) {}

    public record JobSkill(
            String skillId,
            String skillName,
            String category,
            String categoryName,
            BigDecimal weight,
            BigDecimal confidence,
            List<String> evidenceIds,
            List<String> ecosystemEvidenceIds,
            List<String> ecosystemSkillCandidateIds
    ) {}

    public record JobSource(
            String sourceId,
            String name,
            String sourceType,
            String trustLevel,
            String status,
            String rawPostingId,
            String externalId,
            String sourceUrl
    ) {}

    public record JobDetail(
            String jobId,
            String jobNumber,
            String note,
            String jobVersionId,
            String jobName,
            String normalizedName,
            String field,
            String fieldName,
            String level,
            String status,
            int version,
            String definition,
            BigDecimal confidence,
            String reviewStatus,
            String changeReason,
            List<String> coreResponsibilities,
            List<String> applicationScenarios,
            List<JobSource> sources,
            List<JobSkill> requiredSkills,
            List<JobSkill> preferredSkills,
            Instant createdAt,
            Instant publishedAt,
            Instant updatedAt
    ) {}

    public record JobVersionItem(
            String jobVersionId,
            String jobId,
            int version,
            String jobName,
            String definition,
            BigDecimal confidence,
            String reviewStatus,
            String changeReason,
            String reviewer,
            Instant publishedAt,
            Instant createdAt
    ) {}
}
