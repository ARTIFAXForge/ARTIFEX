import type { WorkspaceRole } from '../auth/api.ts'
import { roleHasPermission } from '../auth/permissions.ts'

/**
 * Resume-backed matching is guarded by analysis.run on the server. The role set
 * now lives in the shared matrix so it cannot drift per feature; this stays as a
 * named helper because the call sites read better with the intent spelled out.
 */
export function canRunMatchingWithResume(role: WorkspaceRole): boolean {
  return roleHasPermission(role, 'analysis.run')
}
