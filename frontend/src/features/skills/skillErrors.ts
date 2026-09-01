import { ApiRequestError } from '../../api/client'
import type { SkillRequestOperation } from './types'
import type { LanguagePreference } from '../settings/settingsPreferences'

const operationLabels: Record<SkillRequestOperation, string> = {
  list: '加载技能列表',
  create: '创建技能',
  merge: '合并技能',
  archive: '归档技能',
  unarchive: '取消归档技能',
}

export function getSkillRequestErrorMessage(
  error: unknown,
  operation: SkillRequestOperation,
  language: LanguagePreference = 'zh-CN',
): string {
  const english = language === 'en-US'
  if (error instanceof ApiRequestError) {
    if (error.status === 400) {
      if (operation === 'archive' || operation === 'unarchive') {
        return english ? 'Skill archive parameters are invalid' : '技能归档参数不符合要求'
      }
      return operation === 'merge'
        ? english ? 'Merge parameters are invalid. Check the retained skill, merge list, and reason.' : '合并参数不符合要求，请检查保留技能、待合并技能与合并原因'
        : english ? 'Skill information is invalid. Check the name, category, description, and aliases.' : '技能信息不符合要求，请检查名称、分类、说明和别名'
    }

    if (error.status === 404) {
      if (operation === 'archive' || operation === 'unarchive') {
        return english ? 'The requested skill was not found. Refresh and try again.' : '没有找到请求的技能资源，请刷新列表后重试'
      }
      return operation === 'merge'
        ? english ? 'The retained skill or a skill to merge was not found. Refresh and review the selection.' : '未找到保留技能或待合并技能，请刷新列表后核对'
        : english ? 'The requested skill was not found' : '没有找到请求的技能资源'
    }

    if (error.status === 409) {
      if (operation === 'archive' || operation === 'unarchive') {
        return english ? 'The current skill status does not allow this archive action. Refresh and try again.' : '技能当前状态不允许该归档操作，请刷新列表后重试'
      }
      return operation === 'create'
        ? english ? 'The skill name or alias is already in use. Choose another name or remove the conflicting alias.' : '技能名称或别名已被占用，请使用其他名称或移除冲突别名'
        : english ? 'The skill status, aliases, or relations conflict, so the merge cannot be completed.' : '技能当前状态、别名或关系存在冲突，暂时无法完成合并'
    }

    return error.message
  }

  if (error instanceof TypeError) {
    return english ? 'The skills service is temporarily unavailable. Try again later.' : '技能服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return english ? `An unknown error occurred while performing “${operation}”` : `${operationLabels[operation]}时发生未知错误`
}
