import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react'
import {
  Building2,
  Check,
  ChevronDown,
  LoaderCircle,
  Plus,
  Search,
  Settings,
} from 'lucide-react'

import type { WorkspaceAccessItem, WorkspaceRole } from '../auth/api.ts'
import { useLanguagePreference } from '../settings/useLanguagePreference.ts'
import { CreateWorkspaceDrawer } from './CreateWorkspaceDrawer.tsx'
import { CreateOrganizationModal } from './CreateOrganizationModal.tsx'
import { getOrganizations } from './api.ts'
import { OrganizationSettingsModal } from './OrganizationSettingsModal.tsx'
import type {
  OrganizationRole,
  OrganizationSummary,
} from './types.ts'
import './OrganizationWorkspaces.css'

type LoadState =
  | { status: 'idle' | 'loading' }
  | { status: 'success'; data: OrganizationSummary[] }
  | { status: 'error'; message: string }

const emptyOrganizations: OrganizationSummary[] = []

export type OrganizationWorkspaceSwitcherProps = {
  currentWorkspace: WorkspaceAccessItem
  switchingWorkspaceId: string | null
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onWorkspacesChanged: () => void | Promise<void>
  placement?: 'rail' | 'topbar'
}

const organizationRoleLabels: Record<OrganizationRole, [string, string]> = {
  owner: ['所有者', 'Owner'],
  admin: ['管理员', 'Administrator'],
  member: ['成员', 'Member'],
}

const workspaceRoleLabels: Record<WorkspaceRole, [string, string]> = {
  owner: ['所有者', 'Owner'],
  admin: ['管理员', 'Administrator'],
  data_manager: ['数据管理员', 'Data manager'],
  reviewer: ['审核员', 'Reviewer'],
  analyst: ['分析员', 'Analyst'],
  viewer: ['查看者', 'Viewer'],
}

export function OrganizationWorkspaceSwitcher({
  currentWorkspace,
  switchingWorkspaceId,
  onSwitchWorkspace,
  onWorkspacesChanged,
  placement = 'rail',
}: OrganizationWorkspaceSwitcherProps) {
  const english = useLanguagePreference() === 'en-US'
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const popoverId = useId()
  const [isOpen, setIsOpen] = useState(false)
  const [loadVersion, setLoadVersion] = useState(0)
  const [state, setState] = useState<LoadState>({ status: 'idle' })
  const [query, setQuery] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [createIn, setCreateIn] = useState<OrganizationSummary | null>(null)
  const [createOrganizationOpen, setCreateOrganizationOpen] = useState(false)
  const [settingsOrganization, setSettingsOrganization] = useState<OrganizationSummary | null>(null)

  useEffect(() => {
    if (!isOpen) return
    const controller = new AbortController()
    void getOrganizations(controller.signal)
      .then((organizations) => {
        if (!controller.signal.aborted) {
          setState({ status: 'success', data: organizations })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState({
          status: 'error',
          message: error instanceof Error
            ? error.message
            : (english ? 'Unable to load organizations.' : '无法加载组织。'),
        })
      })
    return () => controller.abort()
  }, [english, isOpen, loadVersion])

  useEffect(() => {
    if (!isOpen) return
    const frame = window.requestAnimationFrame(() => {
      const first = popoverRef.current?.querySelector<HTMLElement>(
        'input, button:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )
      ;(first ?? popoverRef.current)?.focus()
    })

    function handlePointerDown(event: PointerEvent) {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target)) {
        setIsOpen(false)
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setIsOpen(false)
      window.requestAnimationFrame(() => triggerRef.current?.focus())
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      window.cancelAnimationFrame(frame)
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  const organizations = state.status === 'success' ? state.data : emptyOrganizations
  const workspaceCount = organizations.reduce(
    (total, organization) => total + organization.workspaces.length,
    0,
  )
  const filteredOrganizations = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase(english ? 'en-US' : 'zh-CN')
    if (!normalized) return organizations
    return organizations.flatMap((organization) => {
      if (organization.name.toLocaleLowerCase().includes(normalized)) {
        return [organization]
      }
      const workspaces = organization.workspaces.filter((workspace) =>
        workspace.name.toLocaleLowerCase().includes(normalized),
      )
      return workspaces.length > 0 ? [{ ...organization, workspaces }] : []
    })
  }, [english, organizations, query])

  async function switchWorkspace(workspaceId: string) {
    if (workspaceId === currentWorkspace.workspace_id) return
    setActionError(null)
    try {
      await onSwitchWorkspace(workspaceId)
      setIsOpen(false)
    } catch {
      setActionError(
        english
          ? 'Unable to switch workspaces. Retry from this list.'
          : '无法切换工作区，请在当前列表中重试。',
      )
    }
  }

  function closeAndRestoreFocus() {
    setIsOpen(false)
    window.requestAnimationFrame(() => triggerRef.current?.focus())
  }

  async function refreshOrganizationsAndAccess() {
    setLoadVersion((version) => version + 1)
    await onWorkspacesChanged()
  }

  return (
    <div
      ref={rootRef}
      className={`organization-workspace-switcher organization-workspace-switcher--${placement}`}
    >
      <button
        ref={triggerRef}
        className="workspace-navigation__identity"
        type="button"
        aria-label={english
          ? `Switch organization or workspace. Current workspace: ${currentWorkspace.workspace_name}`
          : `切换组织或工作区，当前工作区：${currentWorkspace.workspace_name}`}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-controls={popoverId}
        onClick={() => {
          setActionError(null)
          if (!isOpen) setState({ status: 'loading' })
          setIsOpen(!isOpen)
        }}
      >
        <span className="workspace-navigation__mark" aria-hidden="true">
          <img src="/artifex-agent-mark.png" alt="" />
        </span>
        <span className="workspace-navigation__workspace">
          <strong>{currentWorkspace.workspace_name}</strong>
          <small>{currentWorkspace.organization_name}</small>
        </span>
        <ChevronDown className="organization-workspace-switcher__chevron" size={15} aria-hidden="true" />
      </button>

      {isOpen && (
        <div
          ref={popoverRef}
          id={popoverId}
          className="organization-workspace-switcher__popover"
          role="dialog"
          aria-label={english ? 'Switch organization or workspace' : '切换组织或工作区'}
          tabIndex={-1}
        >
          <header>
            <div>
              <strong>{english ? 'Organizations and workspaces' : '组织与工作区'}</strong>
              <small>{english ? 'Only workspaces you can access are shown.' : '这里只显示你可以访问的工作区。'}</small>
            </div>
            <button type="button" onClick={closeAndRestoreFocus} aria-label={english ? 'Close switcher' : '关闭切换器'}>×</button>
          </header>

          {workspaceCount > 8 && (
            <label className="organization-workspace-switcher__search">
              <Search size={14} aria-hidden="true" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                aria-label={english ? 'Search organizations and workspaces' : '搜索组织和工作区'}
                placeholder={english ? 'Search' : '搜索'}
              />
            </label>
          )}

          {state.status === 'loading' && (
            <p className="organization-workspace-switcher__status" role="status">
              <LoaderCircle className="organization-workspace-spinner" size={15} aria-hidden="true" />
              {english ? 'Loading access…' : '正在加载访问权限…'}
            </p>
          )}
          {state.status === 'error' && (
            <div className="organization-workspace-switcher__status is-error" role="alert">
              <span>{state.message}</span>
              <button
                type="button"
                onClick={() => {
                  setState({ status: 'loading' })
                  setLoadVersion((version) => version + 1)
                }}
              >
                {english ? 'Retry' : '重试'}
              </button>
            </div>
          )}
          {state.status === 'success' && filteredOrganizations.length === 0 && (
            <p className="organization-workspace-switcher__status">
              {english ? 'No matching organizations or workspaces.' : '没有匹配的组织或工作区。'}
            </p>
          )}
          {state.status === 'success' && filteredOrganizations.map((organization) => (
            <section key={organization.organization_id} className="organization-workspace-switcher__group">
              <header>
                <span>
                  <strong>{organization.name}</strong>
                  <small>{english
                    ? organizationRoleLabels[organization.role][1]
                    : organizationRoleLabels[organization.role][0]}</small>
                </span>
                <div className="organization-workspace-switcher__group-actions">
                  <button
                    type="button"
                    aria-label={english ? `Manage organization ${organization.name}` : `管理组织 ${organization.name}`}
                    title={english ? 'Organization settings' : '组织设置'}
                    onClick={() => {
                      setIsOpen(false)
                      setSettingsOrganization(organization)
                    }}
                  >
                    <Settings size={13} aria-hidden="true" />
                  </button>
                  {organization.can_create_workspace && (
                    <button
                      type="button"
                      onClick={() => {
                        setIsOpen(false)
                        setCreateIn(organization)
                      }}
                    >
                      <Plus size={13} aria-hidden="true" />
                      {english ? 'New' : '新建'}
                    </button>
                  )}
                </div>
              </header>
              {organization.workspaces.length === 0 ? (
                <p className="organization-workspace-switcher__empty">
                  {organization.can_create_workspace
                    ? (english ? 'You have no accessible workspaces here yet. Create one to continue.' : '你目前没有可访问的工作区，可以新建一个继续。')
                    : (english ? 'You have no accessible workspaces here. Wait for an administrator to assign access.' : '你目前没有可访问的工作区，请等待管理员分配权限。')}
                </p>
              ) : (
                <div className="organization-workspace-switcher__list">
                  {organization.workspaces.map((workspace) => {
                    const current = workspace.workspace_id === currentWorkspace.workspace_id
                    const switching = workspace.workspace_id === switchingWorkspaceId
                    return (
                      <button
                        key={workspace.workspace_id}
                        type="button"
                        className={current ? 'is-current' : undefined}
                        aria-pressed={current}
                        disabled={current || switching}
                        onClick={() => void switchWorkspace(workspace.workspace_id)}
                      >
                        <span className="organization-workspace-switcher__state" aria-hidden="true">
                          {switching
                            ? <LoaderCircle className="organization-workspace-spinner" size={14} />
                            : current ? <Check size={14} /> : <span />}
                        </span>
                        <strong>{workspace.name}</strong>
                        <small>{english
                          ? workspaceRoleLabels[workspace.role][1]
                          : workspaceRoleLabels[workspace.role][0]}</small>
                      </button>
                    )
                  })}
                </div>
              )}
            </section>
          ))}
          {actionError && <p className="organization-workspace-switcher__feedback" role="alert">{actionError}</p>}
          <footer className="organization-workspace-switcher__footer">
            <button
              type="button"
              onClick={() => {
                setIsOpen(false)
                setCreateOrganizationOpen(true)
              }}
            >
              <Building2 size={14} aria-hidden="true" />
              {english ? 'New organization' : '新建组织'}
            </button>
          </footer>
        </div>
      )}

      {createIn && (
        <CreateWorkspaceDrawer
          organizationId={createIn.organization_id}
          organizationName={createIn.name}
          onClose={() => setCreateIn(null)}
          onEnterWorkspace={onSwitchWorkspace}
          onStayCurrent={refreshOrganizationsAndAccess}
        />
      )}

      {createOrganizationOpen && (
        <CreateOrganizationModal
          onClose={() => setCreateOrganizationOpen(false)}
          onOrganizationCreated={() => {
            setLoadVersion((version) => version + 1)
          }}
          onEnterWorkspace={onSwitchWorkspace}
          onStayCurrent={refreshOrganizationsAndAccess}
        />
      )}

      {settingsOrganization && (
        <OrganizationSettingsModal
          organization={settingsOrganization}
          onClose={() => setSettingsOrganization(null)}
          onOrganizationChanged={async () => {
            await refreshOrganizationsAndAccess()
          }}
        />
      )}
    </div>
  )
}
