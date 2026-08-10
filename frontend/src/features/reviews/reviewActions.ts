import type { WorkspaceRole } from '../auth/api.ts'
import type {
  ReviewAction,
  ReviewItem,
  ReviewItemPage,
  ReviewTransitionInput,
  ReviewTransitionResult,
} from './api.ts'

const reviewDecisionRoles = new Set<WorkspaceRole>([
  'owner',
  'admin',
  'reviewer',
])

const reviewEditingRoles = new Set<WorkspaceRole>([
  'owner',
  'admin',
  'data_manager',
])

const decisionActions = new Set<ReviewAction>(['approve', 'reject'])
const noteRequiredActions = new Set<ReviewAction>(['reject', 'archive'])

export type ReviewTransitionInputResult =
  | { ok: true; input: ReviewTransitionInput }
  | { ok: false; field: 'action' | 'note'; message: string }

export function canPerformReviewAction(
  role: WorkspaceRole | null | undefined,
  action: ReviewAction,
): boolean {
  if (!role) return false
  return decisionActions.has(action)
    ? reviewDecisionRoles.has(role)
    : reviewEditingRoles.has(role)
}

export function getAvailableReviewActions(
  item: Pick<ReviewItem, 'allowed_actions'>,
  role: WorkspaceRole | null | undefined,
): ReviewAction[] {
  const seen = new Set<ReviewAction>()
  return item.allowed_actions.filter((action) => {
    if (seen.has(action) || !canPerformReviewAction(role, action)) {
      return false
    }
    seen.add(action)
    return true
  })
}

export function reviewActionRequiresNote(action: ReviewAction): boolean {
  return noteRequiredActions.has(action)
}

export function buildReviewTransitionInput(
  item: Pick<ReviewItem, 'allowed_actions' | 'status'>,
  role: WorkspaceRole | null | undefined,
  action: ReviewAction,
  note: string,
): ReviewTransitionInputResult {
  if (
    !item.allowed_actions.includes(action) ||
    !canPerformReviewAction(role, action)
  ) {
    return {
      ok: false,
      field: 'action',
      message: '当前状态或角色不允许执行此操作，请刷新后重试。',
    }
  }

  const normalizedNote = note.trim()
  if (reviewActionRequiresNote(action) && !normalizedNote) {
    return {
      ok: false,
      field: 'note',
      message: action === 'reject' ? '请填写驳回说明。' : '请填写归档说明。',
    }
  }

  return {
    ok: true,
    input: {
      action,
      expected_status: item.status,
      ...(normalizedNote ? { note: normalizedNote } : {}),
    },
  }
}

export function applyReviewTransitionResult(
  item: ReviewItem,
  result: ReviewTransitionResult,
): ReviewItem {
  if (
    item.resource_type !== result.resource_type ||
    item.resource_id !== result.resource_id
  ) {
    return item
  }

  return {
    ...item,
    status: result.status,
    allowed_actions: [...result.allowed_actions],
  }
}

export function applyReviewTransitionToPage(
  page: ReviewItemPage,
  result: ReviewTransitionResult,
): ReviewItemPage {
  return {
    ...page,
    items: page.items.map((item) => applyReviewTransitionResult(item, result)),
  }
}
