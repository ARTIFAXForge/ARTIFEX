import { ApiRequestError } from '../../api/client'
import type { SkillRequestOperation } from './types'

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
): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 400) {
      if (operation === 'archive' || operation === 'unarchive') {
        return '技能归档参数不符合要求'
      }
      return operation === 'merge'
        ? '合并参数不符合要求，请检查保留技能、待合并技能与合并原因'
        : '技能信息不符合要求，请检查名称、分类、说明和别名'
    }

    if (error.status === 404) {
      if (operation === 'archive' || operation === 'unarchive') {
        return '没有找到请求的技能资源，请刷新列表后重试'
      }
      return operation === 'merge'
        ? '未找到保留技能或待合并技能，请刷新列表后核对技能编号'
        : '没有找到请求的技能资源'
    }

    if (error.status === 409) {
      if (operation === 'archive' || operation === 'unarchive') {
        return '技能当前状态不允许该归档操作，请刷新列表后重试'
      }
      return operation === 'create'
        ? '技能名称或别名已被占用，请使用其他名称或移除冲突别名'
        : '技能当前状态、别名或关系存在冲突，暂时无法完成合并'
    }

    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接技能服务，请确认后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return `${operationLabels[operation]}时发生未知错误`
}
