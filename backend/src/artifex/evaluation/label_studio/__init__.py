"""Label Studio adapters for the production JD extraction dataset contract."""

from .client import LabelStudioClient, LabelStudioError
from .config import (
    DEFAULT_PROJECTS,
    build_labeling_config,
    load_label_studio_config,
)
from .converters import (
    AnnotationConversionError,
    LabelStudioTaskFailure,
    LabelStudioTaskPreparation,
    annotation_to_review,
    prepare_label_studio_tasks,
    record_to_label_studio_task,
)
from .diff import build_review_diff
from .service import (
    LabelStudioProjectService,
    LabelStudioReviewService,
    LabelStudioTaskService,
    assign_reviewers,
    resolve_project_id,
)

__all__ = [
    "AnnotationConversionError",
    "DEFAULT_PROJECTS",
    "LabelStudioClient",
    "LabelStudioError",
    "LabelStudioProjectService",
    "LabelStudioReviewService",
    "LabelStudioTaskFailure",
    "LabelStudioTaskPreparation",
    "LabelStudioTaskService",
    "annotation_to_review",
    "assign_reviewers",
    "build_labeling_config",
    "build_review_diff",
    "load_label_studio_config",
    "prepare_label_studio_tasks",
    "record_to_label_studio_task",
    "resolve_project_id",
]
