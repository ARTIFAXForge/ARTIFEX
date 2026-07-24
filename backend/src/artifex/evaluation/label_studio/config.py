from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from artifex.models.enums import JobLevel, RequirementType, SkillCategory


LABEL_STUDIO_VERSION = "1.23.0"
DEFAULT_PROJECTS = {
    "gold": "JD-Gold-Review",
    "dev": "JD-Dev-Review",
    "test": "JD-Test-Review",
    "hard_cases": "JD-Hard-Cases-Review",
    "silver_a": "JD-Silver-A-Review",
    "silver_b": "JD-Silver-B-Review",
    "silver_c": "JD-Hard-Cases-Review",
}

EVIDENCE_LABELS = {
    "NORMALIZED_TITLE": "normalized_title_evidence_segment_ids",
    "FIELD": "field_evidence_segment_ids",
    "LEVEL": "level_evidence_segment_ids",
    "DEFINITION": "definition",
    "RESPONSIBILITY": "responsibilities",
    "SKILL_REQUIRED": "skills",
    "SKILL_PREFERRED": "skills",
    "APPLICATION_SCENARIO": "application_scenarios",
}

REVIEW_STATUSES = {
    "approved": "直接通过",
    "modified": "修改后通过",
    "uncertain": "无法判断",
    "rejected": "拒绝",
}

ISSUE_TYPES = {
    "skill_missing": "技能遗漏",
    "skill_false_positive": "技能误抽",
    "evidence_range": "Evidence 范围错误",
    "requirement_type": "Required/Preferred 错误",
    "job_title": "岗位名称错误",
    "field": "岗位领域错误",
    "level": "岗位等级错误",
    "responsibility": "职责错误",
    "multiple_jobs": "多个岗位混杂",
    "raw_jd_quality": "原始 JD 质量问题",
    "hallucination": "远程模型幻觉",
    "schema_mismatch": "Schema 不适用",
    "other": "其他",
}


class LabelStudioSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ARTIFEX_LABEL_STUDIO_",
        env_file=(".env", ".env.label-studio", "../.env.label-studio"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    base_url: str = "http://127.0.0.1:8080"
    api_token: SecretStr = SecretStr("")
    timeout_seconds: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=3, ge=0)


def load_label_studio_config(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} 必须包含 YAML 对象")
    return value


def build_labeling_config(field_codes: list[str]) -> str:
    if not field_codes:
        raise ValueError("Labeling Config 至少需要一个已发布岗位领域")
    field_choices = _choices(sorted(set(field_codes)))
    level_choices = _choices([item.value for item in JobLevel])
    category_choices = _choices([item.value for item in SkillCategory])
    requirement_choices = _choices([item.value for item in RequirementType])
    status_choices = _choices(list(REVIEW_STATUSES))
    issue_choices = _choices(list(ISSUE_TYPES))
    labels = "\n".join(
        f'      <Label value="{escape(name)}"/>' for name in EVIDENCE_LABELS
    )
    return f"""<View>
  <View style="display:grid;grid-template-columns:2fr 1fr;gap:16px">
    <View>
      <Header value="清洗后可追溯文本（在此选择完整 Evidence 片段）"/>
      <Text name="jd_text" value="$annotation_text"/>
      <Labels name="evidence" toName="jd_text" allowOverlap="true">
{labels}
      </Labels>
      <Choices name="skill_category" toName="jd_text" perRegion="true"
               visibleWhen="region-selected" whenTagName="evidence"
               whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED" choice="single">
{category_choices}
      </Choices>
      <TextArea name="skill_name" toName="jd_text" perRegion="true"
                visibleWhen="region-selected" whenTagName="evidence"
                whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"
                rows="1" maxSubmissions="1"/>
      <Choices name="skill_requirement" toName="jd_text" perRegion="true"
               visibleWhen="region-selected" whenTagName="evidence"
               whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED" choice="single">
{requirement_choices}
      </Choices>
      <TextArea name="skill_weight" toName="jd_text" perRegion="true"
                visibleWhen="region-selected" whenTagName="evidence"
                whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"
                rows="1" maxSubmissions="1"/>
      <TextArea name="item_confidence" toName="jd_text" perRegion="true"
                visibleWhen="region-selected" whenTagName="evidence"
                rows="1" maxSubmissions="1"/>
    </View>
    <View>
      <Header value="任务信息"/>
      <Text name="task_summary" value="$task_summary"/>
      <Header value="原始 JD（只读）"/>
      <Text name="raw_jd" value="$raw_text"/>
      <Header value="远程模型原始输出（只读）"/>
      <Text name="raw_model_output" value="$raw_model_output_display"/>
      <Header value="解析后的 Prediction（只读）"/>
      <Text name="parsed_prediction" value="$parsed_prediction_display"/>
    </View>
  </View>
  <Header value="核心结构化字段"/>
  <TextArea name="normalized_title" toName="jd_text" rows="1" maxSubmissions="1"/>
  <Number name="normalized_title_confidence" toName="jd_text" min="0" max="1" step="0.01"/>
  <Choices name="field" toName="jd_text" choice="single-radio" required="true">
{field_choices}
  </Choices>
  <Number name="field_confidence" toName="jd_text" min="0" max="1" step="0.01"/>
  <Choices name="level" toName="jd_text" choice="single-radio" required="true">
{level_choices}
  </Choices>
  <Number name="level_confidence" toName="jd_text" min="0" max="1" step="0.01"/>
  <Number name="overall_confidence" toName="jd_text" min="0" max="1" step="0.01"/>
  <Header value="审核结论"/>
  <Choices name="review_status" toName="jd_text" choice="single-radio" required="true">
{status_choices}
  </Choices>
  <Choices name="issue_types" toName="jd_text" choice="multiple">
{issue_choices}
  </Choices>
  <TextArea name="review_notes" toName="jd_text" rows="3" maxSubmissions="1"/>
</View>"""


def _choices(values: list[str]) -> str:
    return "\n".join(f'      <Choice value="{escape(value)}"/>' for value in values)


__all__ = [
    "DEFAULT_PROJECTS",
    "EVIDENCE_LABELS",
    "ISSUE_TYPES",
    "LABEL_STUDIO_VERSION",
    "LabelStudioSettings",
    "REVIEW_STATUSES",
    "build_labeling_config",
    "load_label_studio_config",
]
