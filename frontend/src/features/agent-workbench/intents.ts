import type { AgentArtifactTab } from './workbenchLogic'

/**
 * The four intents from the design.
 *
 * `workflow_name` is a free-form label the server only format-validates: the
 * runtime plans over one tool catalogue gated by permissions, and does not
 * branch on the workflow. These entries therefore record what the operator
 * asked for and pre-fill the composer — they do not claim four backend tool
 * chains exist.
 */
export type AgentIntent = {
  id: 'discover' | 'update' | 'graph' | 'match'
  label: string
  workflowName: string
  workflowVersion: string
  purpose: string
  placeholder: string
  defaultTab: AgentArtifactTab
}

export const agentIntents: AgentIntent[] = [
  {
    id: 'discover',
    label: '新岗位发现',
    workflowName: 'job_discovery',
    workflowVersion: '1',
    purpose: '发现并定义尚未标准化的新兴岗位',
    placeholder: '描述要发现的领域与时间窗，例如「近 30 天人工智能领域的新兴岗位」…',
    defaultTab: 'definition',
  },
  {
    id: 'update',
    label: '能力动态更新',
    workflowName: 'job_evolution',
    workflowVersion: '1',
    purpose: '比对既有岗位的能力项变化并给出变更说明',
    placeholder: '指定要比对的岗位与版本区间，例如「Java 开发工程师近两个季度的能力变化」…',
    defaultTab: 'changes',
  },
  {
    id: 'graph',
    label: '图谱构建',
    workflowName: 'graph_build',
    workflowVersion: '1',
    purpose: '归一技能项并重建岗位能力图谱',
    placeholder: '指定要重建图谱的岗位或技术栈…',
    defaultTab: 'graph',
  },
  {
    id: 'match',
    label: '匹配诊断',
    workflowName: 'person_job_matching',
    workflowVersion: '1',
    purpose: '比对简历与目标岗位能力图谱并给出差距分析',
    placeholder: '指定简历与目标岗位，例如「把候选人简历与算法工程师 P6 比一遍」…',
    defaultTab: 'match',
  },
]
