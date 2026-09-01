import { useRef, useState } from 'react'
import { Building2, CheckCircle2 } from 'lucide-react'

import { ResourceModal } from '../../components/workspace/ResourceWorkspace.tsx'
import { CreateOrganizationForm } from '../auth/CreateOrganizationForm.tsx'
import { useLanguagePreference } from '../settings/useLanguagePreference.ts'
import type { OrganizationSummary } from './types.ts'
import { CreateWorkspaceDrawer } from './CreateWorkspaceDrawer.tsx'
import './OrganizationWorkspaces.css'

export type CreateOrganizationModalProps = {
  onClose: () => void
  onOrganizationCreated?: (organization: OrganizationSummary) => void | Promise<void>
  onEnterWorkspace: (workspaceId: string) => Promise<void>
  /** Omit when the account currently has no Workspace to remain in. */
  onStayCurrent?: () => void | Promise<void>
}

export function CreateOrganizationModal({
  onClose,
  onOrganizationCreated,
  onEnterWorkspace,
  onStayCurrent,
}: CreateOrganizationModalProps) {
  const english = useLanguagePreference() === 'en-US'
  const completedWorkspaceFlowRef = useRef(false)
  const [created, setCreated] = useState<OrganizationSummary | null>(null)
  const [creatingWorkspace, setCreatingWorkspace] = useState(false)

  if (created && creatingWorkspace) {
    return (
      <CreateWorkspaceDrawer
        organizationId={created.organization_id}
        organizationName={created.name}
        onClose={() => {
          if (completedWorkspaceFlowRef.current) {
            onClose()
          } else {
            setCreatingWorkspace(false)
          }
        }}
        onEnterWorkspace={async (workspaceId) => {
          await onEnterWorkspace(workspaceId)
          completedWorkspaceFlowRef.current = true
        }}
        onStayCurrent={onStayCurrent
          ? async () => {
              await onStayCurrent()
              completedWorkspaceFlowRef.current = true
            }
          : undefined}
      />
    )
  }

  if (created) {
    return (
      <ResourceModal
        eyebrow={english ? 'Organization ready' : 'Organization 已就绪'}
        title={english ? `“${created.name}” was created` : `组织「${created.name}」已创建`}
        description={english
          ? 'The organization is independent from its workspaces. Create the first workspace now, or do it later.'
          : '组织与工作区已经拆分。你可以现在创建首个工作区，也可以稍后再创建。'}
        onClose={onClose}
      >
        <div className="organization-workspace-create__success">
          <CheckCircle2 size={30} aria-hidden="true" />
          <p>
            {english
              ? 'You are the Organization owner. No workspace was created automatically.'
              : '你已成为 Organization 所有者，系统没有自动创建工作区。'}
          </p>
        </div>
        <footer className="organization-workspace-form__actions">
          <button type="button" onClick={onClose}>
            {english ? 'Create later' : '稍后创建'}
          </button>
          <button
            className="rw-button rw-button--primary"
            type="button"
            onClick={() => setCreatingWorkspace(true)}
          >
            {english ? 'Create first workspace' : '创建首个工作区'}
          </button>
        </footer>
      </ResourceModal>
    )
  }

  return (
    <ResourceModal
      eyebrow={english ? 'Organization boundary' : 'Organization 治理边界'}
      title={english ? 'New organization' : '新建组织'}
      description={english
        ? 'Create the membership and governance boundary first. Workspaces remain independent and can be added next.'
        : '先创建成员与治理边界；工作区保持独立，可在下一步按需添加。'}
      onClose={onClose}
      className="organization-create-modal"
    >
      <div className="organization-create-modal__context">
        <Building2 size={18} aria-hidden="true" />
        <span>{english ? 'You will become the Organization owner.' : '创建后你将成为 Organization 所有者。'}</span>
      </div>
      <CreateOrganizationForm
        onCancel={onClose}
        onCreated={(organization) => {
          setCreated(organization)
          if (onOrganizationCreated) {
            void Promise.resolve(onOrganizationCreated(organization)).catch(() => undefined)
          }
        }}
      />
    </ResourceModal>
  )
}
