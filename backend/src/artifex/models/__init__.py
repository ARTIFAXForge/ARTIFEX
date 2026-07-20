"""Domain and persistence models."""

from artifex.models.data_source import (
    Base,
    DataSource,
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.models.enums import (
    JobField,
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
from artifex.models.job import Job, JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportTask,
    ImportTaskItem,
    #RawJobPosting,
    TaskStatus,
)
from artifex.models.skill import Skill
from artifex.models.raw_job_posting import RawJobPosting
__all__ = [
    "Base",
    "DataSource",
    "DataSourceStatus",
    "SourceType",
    "TrustLevel",
    "JobField",
    "JobLevel",
    "RequirementType",
    "ReviewStatus",
    "SkillCategory",
    "Evidence",
    "ExtractionRun",
    "ExtractionStatus",
    "Job",
    "JobSkillEvidence",
    "JobVersion",
    "JobVersionSkill",
    "Skill",
    "CleanedJobPosting",
    "ImportTask",
    "ImportTaskItem",
    "RawJobPosting",
    "TaskStatus",
    "JobResponsibility",
    "JobScenario",
    "JobVersionSource",
]
