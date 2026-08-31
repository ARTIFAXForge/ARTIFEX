export type AgentCommandTemplate = {
  id: string
  label: string
  prompt: string
}

import type { AgentWorkbenchLanguage } from '../i18n'

export const builtInAgentCommands: readonly AgentCommandTemplate[] = [
  {
    id: 'analyze-role',
    label: '分析岗位要求',
    prompt:
      '分析以下岗位的核心职责、必备技能、经验要求和能力层级，并说明判断依据：',
  },
  {
    id: 'build-capability-map',
    label: '生成能力图谱',
    prompt:
      '为以下岗位生成能力图谱，按核心能力、专业技能、工具栈和发展方向组织，并标注必备项：',
  },
  {
    id: 'compare-candidate',
    label: '比较候选人与岗位',
    prompt:
      '比较以下候选人与目标岗位，给出匹配项、差距、风险和建议的下一步：',
  },
  {
    id: 'research-trends',
    label: '研究岗位趋势',
    prompt:
      '研究以下岗位方向的近期变化，整理新兴要求、技能趋势和招聘信号，并说明证据来源：',
  },
]

const builtInAgentCommandsEnglish: readonly AgentCommandTemplate[] = [
  {
    id: 'analyze-role',
    label: 'Analyze role requirements',
    prompt: 'Analyze the core responsibilities, required skills, experience, and proficiency levels for this role, and explain the evidence behind each conclusion:',
  },
  {
    id: 'build-capability-map',
    label: 'Build a capability map',
    prompt: 'Build a capability map for this role, organized by core capabilities, professional skills, tool stack, and growth directions, and mark the required items:',
  },
  {
    id: 'compare-candidate',
    label: 'Compare candidate to role',
    prompt: 'Compare this candidate with the target role and summarize matches, gaps, risks, and recommended next steps:',
  },
  {
    id: 'research-trends',
    label: 'Research role trends',
    prompt: 'Research recent changes in this role family, summarize emerging requirements, skill trends, and hiring signals, and cite the supporting evidence:',
  },
]

export function getBuiltInAgentCommands(
  language: AgentWorkbenchLanguage,
): readonly AgentCommandTemplate[] {
  return language === 'en-US' ? builtInAgentCommandsEnglish : builtInAgentCommands
}
