"""Domain and persistence models."""

from artifex.models.audit import AuditLog
from artifex.models.base import DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.models.data_source import (
    Base,
    DataSource,
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.models.enums import (
    JobLevel,
    RequirementType,
    ReviewStatus,
    SkillCategory,
)
from artifex.models.extraction import (
    Evidence,
    ExtractionRun,
    ExtractionStatus,
)
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.models.job import Job, JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportTask,
    ImportTaskItem,
    # RawJobPosting,
    TaskStatus,
)
from artifex.models.identity import (
    AuthIdentity,
    AuthLoginThrottle,
    AuthSession,
    LocalPasswordCredential,
    Organization,
    OrganizationMembership,
    SSOOAuthState,
    User,
    Workspace,
    WorkspaceApiKey,
    WorkspaceInvitation,
    WorkspaceMembership,
)
from artifex.models.matching import (
    LearningPathStep,
    MatchResult,
    MatchStatus,
    RecommendationItem,
    RecommendationPriority,
    SkillMatchType,
)
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.models.skill import Skill, SkillAlias
from artifex.models.skill_pair_review import SkillPairReviewRecord
from artifex.models.occupation_field import OccupationField
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.resume import (
    Resume,
    ResumeJobSkillMapping,
    ResumeJobSkillMappingType,
    ResumeParseRun,
    ResumeParseStatus,
    ResumeRunSkill,
    ResumeSkill,
    ResumeSkillAlias,
    ResumeSkillRelation,
    ResumeSkillRelationType,
    ResumeSkillReviewCandidate,
    ResumeSkillReviewMode,
    ResumeSkillReviewStatus,
    ResumeSkillResolutionMethod,
    ResumeSkillResolutionStatus,
)

__all__ = [
    "AuditLog",
    "AuthIdentity",
    "AuthLoginThrottle",
    "AuthSession",
    "Base",
    "DEFAULT_ORGANIZATION_ID",
    "DEFAULT_WORKSPACE_ID",
    "DataSource",
    "DataSourceStatus",
    "SourceType",
    "TrustLevel",
    "JobLevel",
    "RequirementType",
    "ReviewStatus",
    "SkillCategory",
    "Evidence",
    "ExtractionRun",
    "ExtractionStatus",
    "GraphSnapshot",
    "Job",
    "JobSkillEvidence",
    "JobVersion",
    "JobVersionSkill",
    "Skill",
    "SkillAlias",
    "SkillPairReviewRecord",
    "CleanedJobPosting",
    "ImportTask",
    "ImportTaskItem",
    "LearningPathStep",
    "LocalPasswordCredential",
    "MatchResult",
    "MatchStatus",
    "Organization",
    "OrganizationMembership",
    "SSOOAuthState",
    "RawJobPosting",
    "RecommendationItem",
    "RecommendationPriority",
    "SkillMatchType",
    "TaskStatus",
    "User",
    "Workspace",
    "WorkspaceApiKey",
    "WorkspaceInvitation",
    "WorkspaceMembership",
    "OutboxEvent",
    "OutboxEventType",
    "OutboxStatus",
    "OccupationField",
    "Resume",
    "ResumeJobSkillMapping",
    "ResumeJobSkillMappingType",
    "ResumeParseRun",
    "ResumeParseStatus",
    "ResumeRunSkill",
    "ResumeSkill",
    "ResumeSkillAlias",
    "ResumeSkillRelation",
    "ResumeSkillRelationType",
    "ResumeSkillReviewCandidate",
    "ResumeSkillReviewMode",
    "ResumeSkillReviewStatus",
    "ResumeSkillResolutionMethod",
    "ResumeSkillResolutionStatus",
]
