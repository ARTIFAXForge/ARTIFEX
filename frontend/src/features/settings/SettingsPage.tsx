import { lazy, Suspense, useState } from 'react'
import {
  BriefcaseBusiness,
  Building2,
  ChevronRight,
  CircleHelp,
  Languages,
  Monitor,
  Moon,
  ShieldCheck,
  Sun,
  UserRound,
} from 'lucide-react'

import {
  getSettingsHref,
  settingsTabs,
  type SettingsTab,
} from '../../components/navigation/workspaceLocation'
import {
  applyThemePreference,
  readStoredTheme,
  writeStoredTheme,
  type ThemePreference,
} from '../../components/shell/theme'
import { formatVersionTimestamp } from '../../buildInfo'
import { AccountSecurityPanel } from '../auth/AccountSecurityPanel'
import { CreateOrganizationForm } from '../auth/CreateOrganizationForm'
import type { CurrentUser, WorkspaceAccessItem } from '../auth/api'
import { workspaceRoleLabels } from '../auth/permissions'
import { LanguageDialog } from './LanguageDialog'
import {
  applyAccentPreference,
  readAccentPreference,
  readLanguagePreference,
  writeAccentPreference,
  writeLanguagePreference,
  type AccentPreference,
  type LanguagePreference,
} from './settingsPreferences'
import './SettingsPage.css'

const WorkspaceAdminPage = lazy(() =>
  import('../workspace-admin/WorkspaceAdminPage').then((module) => ({
    default: module.WorkspaceAdminPage,
  })),
)

const tabMeta: Record<
  SettingsTab,
  { label: string; description: string; icon: typeof UserRound }
> = {
  account: {
    label: '账户',
    description: '只影响这台设备上的你，不影响工作区里的其他人。',
    icon: UserRound,
  },
  workspace: {
    label: '工作区',
    description: '成员、邀请与凭据；改动对工作区里的所有人生效。',
    icon: BriefcaseBusiness,
  },
  about: {
    label: '关于',
    description: '当前构建、运行模式与身份上下文。',
    icon: CircleHelp,
  },
}

const themeOptions: Array<{
  value: ThemePreference
  label: string
  icon: typeof Monitor
}> = [
  { value: 'system', label: '跟随系统', icon: Monitor },
  { value: 'light', label: '浅色', icon: Sun },
  { value: 'dark', label: '深色', icon: Moon },
]

const accentOptions: Array<{ value: AccentPreference; label: string }> = [
  { value: 'graphite', label: '石墨' },
  { value: 'blue', label: '蓝色' },
  { value: 'forest', label: '森林' },
  { value: 'violet', label: '紫罗兰' },
]

export type SettingsPageProps = {
  tab: SettingsTab
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
  /** Mirrors member.manage / api_key.manage / workspace.* on the server. */
  canManageMembers: boolean
  canManageApiKeys: boolean
  canConfigure: boolean
  canTransfer: boolean
  canDelete: boolean
  onSelectTab: (tab: SettingsTab) => void
  onWorkspaceChanged: () => void
}

export function SettingsPage({
  tab,
  user,
  currentWorkspace,
  canManageMembers,
  canManageApiKeys,
  canConfigure,
  canTransfer,
  canDelete,
  onSelectTab,
  onWorkspaceChanged,
}: SettingsPageProps) {
  const meta = tabMeta[tab]

  return (
    <section className="settings-page" aria-labelledby="settings-page-title">
      <header className="settings-page__header">
        <p className="settings-page__eyebrow">工作区 / 设置</p>
        <h1 id="settings-page-title">设置</h1>
        <p className="settings-page__lede">{meta.description}</p>
      </header>

      <div className="settings-page__body">
        <nav className="settings-page__nav" aria-label="设置分区">
          {settingsTabs.map((candidate) => {
            const Icon = tabMeta[candidate].icon
            const isCurrent = candidate === tab
            return (
              <a
                key={candidate}
                className={isCurrent ? 'is-current' : undefined}
                href={getSettingsHref(candidate)}
                aria-current={isCurrent ? 'page' : undefined}
                onClick={(event) => {
                  // 左键平导航走前端路由；中键/新标签页保持浏览器默认行为。
                  if (event.metaKey || event.ctrlKey || event.shiftKey) return
                  event.preventDefault()
                  onSelectTab(candidate)
                }}
              >
                <Icon aria-hidden="true" size={16} strokeWidth={1.8} />
                <span>{tabMeta[candidate].label}</span>
              </a>
            )
          })}
        </nav>

        <div className="settings-page__content">
          {tab === 'account' && <AccountSettings user={user} />}
          {tab === 'workspace' && (
            <>
              <Suspense
                fallback={
                  <p className="settings-page__loading" role="status">
                    正在加载工作区设置……
                  </p>
                }
              >
                <WorkspaceAdminPage
                  key={currentWorkspace.workspace_id}
                  workspaceId={currentWorkspace.workspace_id}
                  workspaceName={currentWorkspace.workspace_name}
                  canManageMembers={canManageMembers}
                  canManageApiKeys={canManageApiKeys}
                  canConfigure={canConfigure}
                  canTransfer={canTransfer}
                  canDelete={canDelete}
                  onWorkspaceChanged={onWorkspaceChanged}
                />
              </Suspense>
              <OrganizationSettings onCreated={onWorkspaceChanged} />
            </>
          )}
          {tab === 'about' && (
            <AboutSettings user={user} currentWorkspace={currentWorkspace} />
          )}
        </div>
      </div>
    </section>
  )
}

function SettingsPanel({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <section className="settings-panel" aria-label={title}>
      <header className="settings-panel__heading">
        <h2>{title}</h2>
        <p>{description}</p>
      </header>
      <div className="settings-panel__body">{children}</div>
    </section>
  )
}

/**
 * 建组织此前只在「一个工作区都没有」的空状态页上出现过；已经在用的人想再开
 * 一条业务线，只能去登出或换账号。接口本身对任何已登录用户都开放，把它摆到
 * 设置里只是把已有能力说清楚，不是放宽权限。
 */
function OrganizationSettings({ onCreated }: { onCreated: () => void }) {
  const [isFormOpen, setIsFormOpen] = useState(false)

  return (
    <SettingsPanel
      title="组织"
      description="新建组织会连带创建它的第一个工作区，并把你设为所有者。"
    >
      {isFormOpen ? (
        <CreateOrganizationForm
          onCreated={() => {
            setIsFormOpen(false)
            onCreated()
          }}
          onCancel={() => setIsFormOpen(false)}
        />
      ) : (
        <button
          className="settings-panel__action"
          type="button"
          onClick={() => setIsFormOpen(true)}
        >
          <Building2 aria-hidden="true" size={17} strokeWidth={1.8} />
          <span>
            <strong>新建组织</strong>
            <small>为另一条业务线开一个独立的组织与工作区</small>
          </span>
          <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
        </button>
      )}
    </SettingsPanel>
  )
}

function AccountSettings({ user }: { user: CurrentUser }) {
  const [theme, setTheme] = useState<ThemePreference>(() => readStoredTheme())
  const [accent, setAccent] = useState<AccentPreference>(() =>
    readAccentPreference(),
  )
  const [language, setLanguage] = useState<LanguagePreference>(() =>
    readLanguagePreference(),
  )
  const [isLanguageDialogOpen, setIsLanguageDialogOpen] = useState(false)
  const [isSecurityPanelOpen, setIsSecurityPanelOpen] = useState(false)

  const displayName =
    user.display_name.trim() || user.email?.trim() || 'ARTIFEX 用户'
  const [initial] = Array.from(displayName)

  function selectTheme(next: ThemePreference) {
    setTheme(next)
    applyThemePreference(next)
    writeStoredTheme(next)
  }

  function selectAccent(next: AccentPreference) {
    setAccent(next)
    applyAccentPreference(next)
    writeAccentPreference(next)
  }

  return (
    <>
      <SettingsPanel
        title="个人资料"
        description="显示名称与邮箱来自登录身份，改名请联系工作区所有者。"
      >
        <div className="settings-panel__profile">
          <span className="settings-panel__avatar" aria-hidden="true">
            {initial?.toLocaleUpperCase('zh-CN') ?? '用'}
          </span>
          <div>
            <strong>{displayName}</strong>
            {user.email?.trim() && <span>{user.email}</span>}
          </div>
        </div>
      </SettingsPanel>

      <SettingsPanel
        title="外观"
        description="只存在这台设备的浏览器里，不会同步给其他成员。"
      >
        <div className="settings-panel__row">
          <div className="settings-panel__copy">
            <strong>主题</strong>
            <span>选择浅色、深色或跟随系统。</span>
          </div>
          <div className="settings-panel__segmented" role="group" aria-label="主题">
            {themeOptions.map((option) => {
              const Icon = option.icon
              const isCurrent = option.value === theme
              return (
                <button
                  key={option.value}
                  className={isCurrent ? 'is-current' : undefined}
                  type="button"
                  aria-pressed={isCurrent}
                  onClick={() => selectTheme(option.value)}
                >
                  <Icon aria-hidden="true" size={15} strokeWidth={1.8} />
                  <span>{option.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div className="settings-panel__row">
          <div className="settings-panel__copy">
            <strong>强调色</strong>
            <span>用于链接、焦点环和少量交互提示。</span>
          </div>
          <div className="settings-panel__accents" role="group" aria-label="强调色">
            {accentOptions.map((option) => {
              const isCurrent = option.value === accent
              return (
                <button
                  key={option.value}
                  className={[
                    'settings-panel__accent',
                    'settings-panel__accent--' + option.value,
                    isCurrent ? 'is-current' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  type="button"
                  aria-label={'强调色：' + option.label}
                  aria-pressed={isCurrent}
                  title={option.label}
                  onClick={() => selectAccent(option.value)}
                >
                  <span aria-hidden="true" />
                </button>
              )
            })}
          </div>
        </div>

        <button
          className="settings-panel__action"
          type="button"
          onClick={() => setIsLanguageDialogOpen(true)}
        >
          <Languages aria-hidden="true" size={17} strokeWidth={1.8} />
          <span>
            <strong>界面语言</strong>
            <small>当前：{language === 'en-US' ? 'English' : '简体中文'}</small>
          </span>
          <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
        </button>
      </SettingsPanel>

      <SettingsPanel
        title="账号与登录"
        description="密码由登录方式本身管理；这里只处理第三方身份的绑定关系。"
      >
        <button
          className="settings-panel__action"
          type="button"
          onClick={() => setIsSecurityPanelOpen(true)}
        >
          <ShieldCheck aria-hidden="true" size={17} strokeWidth={1.8} />
          <span>
            <strong>账号与登录方式</strong>
            <small>绑定或解绑飞书、钉钉、微信等第三方身份</small>
          </span>
          <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
        </button>
      </SettingsPanel>

      {isLanguageDialogOpen && (
        <LanguageDialog
          value={language}
          onChange={(next) => {
            setLanguage(next)
            writeLanguagePreference(next)
          }}
          onClose={() => setIsLanguageDialogOpen(false)}
        />
      )}

      {isSecurityPanelOpen && (
        <AccountSecurityPanel
          callbackFeedback={null}
          callbackVerificationProvider={null}
          onClose={() => setIsSecurityPanelOpen(false)}
        />
      )}
    </>
  )
}

type ViteEnvironment = {
  VITE_ARTIFEX_VERSION_TIME?: string
  VITE_ARTIFEX_PREVIEW_MODE?: string
  MODE?: string
}

function readEnvironment(): ViteEnvironment {
  return (
    (import.meta as ImportMeta & { env?: ViteEnvironment }).env ?? {}
  )
}

function AboutSettings({
  user,
  currentWorkspace,
}: {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
}) {
  const environment = readEnvironment()
  const versionTime = environment.VITE_ARTIFEX_VERSION_TIME
  const isPreview = environment.VITE_ARTIFEX_PREVIEW_MODE === 'mock'

  return (
    <>
      <SettingsPanel
        title="构建"
        description="定位问题时先对齐这几项，再去比对服务端日志。"
      >
        <dl className="settings-panel__facts">
          <div>
            <dt>构建时间</dt>
            <dd>{versionTime ? formatVersionTimestamp(versionTime) : '时间未知'}</dd>
          </div>
          <div>
            <dt>运行模式</dt>
            <dd>{environment.MODE ?? '未知'}</dd>
          </div>
          <div>
            <dt>数据来源</dt>
            <dd>{isPreview ? '本地预览（mock 数据）' : '后端服务'}</dd>
          </div>
        </dl>
        {isPreview && (
          <p className="settings-panel__notice" role="note">
            当前界面读的是本地 mock 数据，任何写操作都不会进入真实工作区。
          </p>
        )}
      </SettingsPanel>

      <SettingsPanel
        title="当前身份"
        description="出现「没有权限」时，先看这里的角色对不对得上。"
      >
        <dl className="settings-panel__facts">
          <div>
            <dt>账号</dt>
            <dd>{user.email?.trim() || user.display_name}</dd>
          </div>
          <div>
            <dt>工作区</dt>
            <dd>{currentWorkspace.workspace_name}</dd>
          </div>
          <div>
            <dt>组织</dt>
            <dd>{currentWorkspace.organization_name}</dd>
          </div>
          <div>
            <dt>角色</dt>
            <dd>
              {workspaceRoleLabels[currentWorkspace.role] ?? currentWorkspace.role}
            </dd>
          </div>
          <div>
            <dt>可访问工作区</dt>
            <dd>{user.workspaces.length} 个</dd>
          </div>
        </dl>
      </SettingsPanel>
    </>
  )
}
