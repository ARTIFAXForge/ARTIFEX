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

EVIDENCE_LABEL_DISPLAY = {
    "NORMALIZED_TITLE": "岗位名称",
    "FIELD": "岗位领域",
    "LEVEL": "岗位等级",
    "DEFINITION": "岗位定义",
    "RESPONSIBILITY": "岗位职责",
    "SKILL_REQUIRED": "必需技能",
    "SKILL_PREFERRED": "优先技能",
    "APPLICATION_SCENARIO": "应用场景",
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


def build_labeling_config(
    field_codes: list[str],
    *,
    hard_cases: bool = False,
) -> str:
    if not field_codes:
        raise ValueError("Labeling Config 至少需要一个已发布岗位领域")
    field_choices = _choices(sorted(set(field_codes)))
    level_choices = _choices([item.value for item in JobLevel])
    category_choices = _choices([item.value for item in SkillCategory])
    requirement_choices = _choices([item.value for item in RequirementType])
    status_choices = _choices(
        REVIEW_STATUSES,
        hotkeys={
            "approved": "1",
            "modified": "2",
            "uncertain": "3",
            "rejected": "4",
        },
    )
    issue_choices = _choices(ISSUE_TYPES)
    labels = "\n".join(
        (
            f'        <Label value="{escape(name)}" '
            f'html="{escape(EVIDENCE_LABEL_DISPLAY[name])}"/>'
        )
        for name in EVIDENCE_LABELS
    )
    hard_case_panel = (
        """  <View className="hard-case-panel">
    <Header value="Hard Case 分诊"/>
    <Text name="hard_case_summary" value="$hard_case_summary"/>
    <Text name="hard_case_instruction"
          value="先判断当前结果能否直接使用；只有选择“修改后通过”才需要编辑结构化字段和 Evidence。"/>
  </View>
"""
        if hard_cases
        else ""
    )
    approved_label = "确认可用" if hard_cases else "直接通过"
    status_choices = status_choices.replace("直接通过", approved_label)
    return f"""<View>
  <Style>
    .decision-bar {{
      position: sticky;
      top: 0;
      z-index: 10;
      padding: 12px 16px;
      margin-bottom: 16px;
      border: 1px solid #d9e2f2;
      border-radius: 10px;
      background: #f7faff;
    }}
    .review-grid {{
      display: grid;
      grid-template-columns: minmax(0, 3fr) minmax(280px, 2fr);
      gap: 16px;
      align-items: start;
    }}
    .review-card {{
      padding: 12px 16px;
      border: 1px solid #e5e7eb;
      border-radius: 10px;
      background: #ffffff;
    }}
    .hard-case-panel {{
      padding: 12px 16px;
      margin-bottom: 16px;
      border: 1px solid #f2c46d;
      border-radius: 10px;
      background: #fff8e8;
    }}
    .edit-grid {{
      display: grid;
      grid-template-columns: minmax(0, 3fr) minmax(280px, 2fr);
      gap: 16px;
      align-items: start;
      margin-top: 16px;
    }}
    .edit-panel {{
      padding: 12px 16px;
      border: 1px solid #cbd5e1;
      border-radius: 10px;
      background: #f8fafc;
    }}
    .confidence-panel {{
      padding: 12px 16px;
      border: 1px solid #93c5fd;
      border-radius: 10px;
      background: #eff6ff;
    }}
    .evidence-editor {{
      padding: 12px 16px;
      margin-top: 16px;
      border: 1px solid #c4b5fd;
      border-radius: 10px;
      background: #faf5ff;
    }}
    .htx-text {{ white-space: pre-wrap; }}
  </Style>
  <View className="decision-bar">
    <Header value="审核结论（快捷键 1 / 2 / 3 / 4）"/>
    <Choices name="review_status" toName="jd_text" choice="single-radio"
             showInline="true" required="true"
             requiredMessage="请选择审核结论">
{status_choices}
    </Choices>
  </View>
{hard_case_panel}  <View className="review-grid">
    <View className="review-card">
      <Header value="JD 原文与 Evidence"/>
      <Text name="jd_text" value="$annotation_text"/>
    </View>
    <View className="review-card">
      <Header value="结构化抽取结果"/>
      <Text name="prediction_summary" value="$prediction_summary"/>
      <Collapse>
        <Panel value="任务元信息">
          <Text name="task_summary" value="$task_summary"/>
        </Panel>
      </Collapse>
    </View>
  </View>
  <View visibleWhen="choice-selected" whenTagName="review_status"
        whenChoiceValue="modified">
    <Header value="修改模式"/>
    <View className="edit-grid">
      <View className="edit-panel">
        <Header value="核心结构化字段"/>
        <Header value="规范岗位名称"/>
        <TextArea name="normalized_title" toName="jd_text" rows="1"
                  maxSubmissions="1"/>
        <Header value="岗位领域"/>
        <Choices name="field" toName="jd_text" choice="single-radio"
                 required="true">
{field_choices}
        </Choices>
        <Header value="岗位等级"/>
        <Choices name="level" toName="jd_text" choice="single-radio"
                 required="true">
{level_choices}
        </Choices>
      </View>
      <View className="confidence-panel">
        <Header value="全局置信度（均为 0 到 1，可直接修改）"/>
        <Header value="岗位名称置信度"/>
        <Number name="normalized_title_confidence" toName="jd_text"
                min="0" max="1" step="0.01"/>
        <Header value="岗位领域置信度"/>
        <Number name="field_confidence" toName="jd_text"
                min="0" max="1" step="0.01"/>
        <Header value="岗位等级置信度"/>
        <Number name="level_confidence" toName="jd_text"
                min="0" max="1" step="0.01"/>
        <Header value="整体置信度"/>
        <Number name="overall_confidence" toName="jd_text"
                min="0" max="1" step="0.01"/>
      </View>
    </View>
    <View className="evidence-editor">
      <Header value="Evidence 与逐项参数"/>
      <Text name="evidence_edit_instruction"
            value="点击上方 JD 中的彩色 Evidence 片段后编辑。所有条目均可修改置信度；技能条目还可修改名称、类别、必需/优先和权重。"/>
    </View>
    <Labels name="evidence" toName="jd_text" allowOverlap="true">
{labels}
    </Labels>
    <Header value="所选条目的置信度（0 到 1）"
            visibleWhen="region-selected" whenTagName="evidence"/>
    <TextArea name="item_confidence" toName="jd_text" perRegion="true"
              visibleWhen="region-selected" whenTagName="evidence"
              placeholder="请输入 0 到 1，例如 0.90"
              rows="1" maxSubmissions="1"/>
    <Header value="所选技能的名称"
            visibleWhen="region-selected" whenTagName="evidence"
            whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"/>
    <TextArea name="skill_name" toName="jd_text" perRegion="true"
              visibleWhen="region-selected" whenTagName="evidence"
              whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"
              placeholder="规范技能名称"
              rows="1" maxSubmissions="1"/>
    <Header value="所选技能的类别"
            visibleWhen="region-selected" whenTagName="evidence"
            whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"/>
    <Choices name="skill_category" toName="jd_text" perRegion="true"
             visibleWhen="region-selected" whenTagName="evidence"
             whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED" choice="single">
{category_choices}
    </Choices>
    <Header value="所选技能的要求类型"
            visibleWhen="region-selected" whenTagName="evidence"
            whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"/>
    <Choices name="skill_requirement" toName="jd_text" perRegion="true"
             visibleWhen="region-selected" whenTagName="evidence"
             whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED" choice="single">
{requirement_choices}
    </Choices>
    <Header value="所选技能的权重（0 到 1）"
            visibleWhen="region-selected" whenTagName="evidence"
            whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"/>
    <TextArea name="skill_weight" toName="jd_text" perRegion="true"
              visibleWhen="region-selected" whenTagName="evidence"
              whenLabelValue="SKILL_REQUIRED,SKILL_PREFERRED"
              placeholder="请输入 0 到 1，例如 0.80"
              rows="1" maxSubmissions="1"/>
  </View>
  <View visibleWhen="choice-selected" whenTagName="review_status"
        whenChoiceValue="modified,uncertain,rejected">
    <Header value="问题类型"/>
    <Choices name="issue_types" toName="jd_text" choice="multiple">
{issue_choices}
    </Choices>
    <Header value="审核备注"/>
    <TextArea name="review_notes" toName="jd_text" rows="3"
              maxSubmissions="1"/>
  </View>
</View>"""


def _choices(
    values: list[str] | dict[str, str],
    *,
    hotkeys: dict[str, str] | None = None,
) -> str:
    labels = values if isinstance(values, dict) else {value: value for value in values}
    result: list[str] = []
    for value, label in labels.items():
        hotkey = (
            f' hotkey="{escape(hotkeys[value])}"'
            if hotkeys is not None and value in hotkeys
            else ""
        )
        result.append(
            f'      <Choice value="{escape(value)}" '
            f'html="{escape(label)}"{hotkey}/>'
        )
    return "\n".join(result)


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
