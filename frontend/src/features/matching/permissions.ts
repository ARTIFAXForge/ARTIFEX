import type { WorkspaceRole } from '../auth/api.ts'

/** Mirrors the backend ANALYSIS_RUN role set for resume-backed matching. */
export function canRunMatchingWithResume(role: WorkspaceRole): boolean {
  return role !== 'viewer'
}
