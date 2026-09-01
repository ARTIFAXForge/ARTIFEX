import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import {
  ChevronRight,
  CircleHelp,
  Languages,
  Monitor,
  Moon,
  Palette,
  Pencil,
  ShieldCheck,
  Sun,
  UserRound,
} from 'lucide-react'

import {
  getSettingsHref,
  type SettingsTab,
} from '../../components/navigation/workspaceLocation'
import { ApiRequestError } from '../../api/client'
import {
  applyThemePreference,
  readStoredTheme,
  writeStoredTheme,
  type ThemePreference,
} from '../../components/shell/theme'
import { formatVersionTimestamp } from '../../buildInfo'
import { AccountSecurityPanel } from '../auth/AccountSecurityPanel'
import {
  uploadCurrentUserAvatar,
  type CurrentUser,
  type WorkspaceAccessItem,
} from '../auth/api'
import { workspaceRoleLabels } from '../auth/permissions'
import { LanguageDialog } from './LanguageDialog'
import {
  applyAccentPreference,
  readAccentPreference,
  writeAccentPreference,
  writeLanguagePreference,
  type AccentPreference,
  type LanguagePreference,
} from './settingsPreferences'
import { useLanguagePreference } from './useLanguagePreference'
import {
  clearUserAvatarOverride,
  legacyUserAvatarToFile,
  readLegacyUserAvatar,
  removeLegacyUserAvatar,
  setUserAvatarOverride,
  useUserAvatar,
  UserAvatarPreferenceError,
  validateUserAvatarFile,
} from './userAvatarPreference'
import './SettingsPage.css'

const WorkspaceAdminPage = lazy(() =>
  import('../workspace-admin/WorkspaceAdminPage').then((module) => ({
    default: module.WorkspaceAdminPage,
  })),
)

const preferenceTabs = [
  'account',
  'appearance',
  'language',
  'security',
  'about',
] as const

const tabMeta: Record<
  (typeof preferenceTabs)[number],
  { label: string; labelEn: string; icon: typeof UserRound }
> = {
  account: {
    label: '个人资料',
    labelEn: 'Profile',
    icon: UserRound,
  },
  appearance: {
    label: '外观',
    labelEn: 'Appearance',
    icon: Palette,
  },
  language: {
    label: '语言',
    labelEn: 'Language',
    icon: Languages,
  },
  security: {
    label: '账号安全',
    labelEn: 'Account security',
    icon: ShieldCheck,
  },
  about: {
    label: '关于',
    labelEn: 'About',
    icon: CircleHelp,
  },
}

const themeOptions: Array<{
  value: ThemePreference
  label: string
  labelEn: string
  icon: typeof Monitor
}> = [
  { value: 'system', label: '跟随系统', labelEn: 'System', icon: Monitor },
  { value: 'light', label: '浅色', labelEn: 'Light', icon: Sun },
  { value: 'dark', label: '深色', labelEn: 'Dark', icon: Moon },
]

const accentOptions: Array<{
  value: AccentPreference
  label: string
  labelEn: string
}> = [
  { value: 'graphite', label: '石墨', labelEn: 'Graphite' },
  { value: 'blue', label: '蓝色', labelEn: 'Blue' },
  { value: 'forest', label: '森林', labelEn: 'Forest' },
  { value: 'violet', label: '紫罗兰', labelEn: 'Violet' },
]

export type SettingsPageProps = {
  tab: SettingsTab
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
  /** Mirrors member.manage / api_key.manage / workspace.* on the server. */
  canManageMembers: boolean
  canManageApiKeys: boolean
  canTransfer: boolean
  canDelete: boolean
  onSelectTab: (tab: SettingsTab) => void
  onWorkspaceChanged: () => void | Promise<void>
  onSwitchWorkspace?: (workspaceId: string) => Promise<void>
}

export function SettingsPage({
  tab,
  user,
  currentWorkspace,
  canManageMembers,
  canManageApiKeys,
  canTransfer,
  canDelete,
  onSelectTab,
  onWorkspaceChanged,
  onSwitchWorkspace,
}: SettingsPageProps) {
  const language = useLanguagePreference()
  const english = language === 'en-US'

  if (tab === 'workspace') {
    return (
      <Suspense
        fallback={
          <p className="settings-page__loading" role="status">
            {english ? 'Loading workspace administration…' : '正在加载工作区管理……'}
          </p>
        }
      >
        <WorkspaceAdminPage
          key={currentWorkspace.workspace_id}
          organizationId={currentWorkspace.organization_id}
          organizationName={currentWorkspace.organization_name}
          workspaceId={currentWorkspace.workspace_id}
          workspaceName={currentWorkspace.workspace_name}
          canManageMembers={canManageMembers}
          canManageApiKeys={canManageApiKeys}
          canTransfer={canTransfer}
          canDelete={canDelete}
          onWorkspaceChanged={onWorkspaceChanged}
          onSwitchWorkspace={onSwitchWorkspace}
        />
      </Suspense>
    )
  }

  return (
    <section
      className="settings-page settings-page--preferences"
      aria-labelledby="settings-page-title"
    >
      <header className="settings-page__header">
        <h1 id="settings-page-title">
          {english ? 'Settings' : '设置'}
        </h1>
      </header>

      <div className="settings-page__body">
        <nav
          className="settings-page__nav"
          aria-label={english ? 'Settings sections' : '设置分区'}
        >
          {preferenceTabs.map((candidate) => {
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
                <span>
                  {english
                    ? tabMeta[candidate].labelEn
                    : tabMeta[candidate].label}
                </span>
              </a>
            )
          })}
        </nav>

        <div className="settings-page__content">
          {tab === 'account' && <ProfileSettings user={user} language={language} />}
          {tab === 'appearance' && <AppearanceSettings language={language} />}
          {tab === 'language' && <LanguageSettings language={language} />}
          {tab === 'security' && <SecuritySettings language={language} />}
          {tab === 'about' && (
            <AboutSettings
              user={user}
              currentWorkspace={currentWorkspace}
              language={language}
            />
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
  description?: string
  children: React.ReactNode
}) {
  return (
    <section className="settings-panel" aria-label={title}>
      <header className="settings-panel__heading">
        <h2>{title}</h2>
        {description && <p>{description}</p>}
      </header>
      <div className="settings-panel__body">{children}</div>
    </section>
  )
}

function ProfileSettings({
  user,
  language,
}: {
  user: CurrentUser
  language: LanguagePreference
}) {
  const english = language === 'en-US'
  const displayName = user.display_name.trim()
    || user.email?.trim()
    || (english ? 'ARTIFEX user' : 'ARTIFEX 用户')
  const [initial] = Array.from(displayName)
  const avatarUrl = useUserAvatar(user.user_id, user.avatar_url)
  const avatarInputRef = useRef<HTMLInputElement>(null)
  const [avatarError, setAvatarError] = useState<string | null>(null)
  const [isReadingAvatar, setIsReadingAvatar] = useState(false)

  function avatarErrorMessage(error: unknown): string {
    if (error instanceof UserAvatarPreferenceError) {
      if (error.code === 'unsupported_type') {
        return english
          ? 'Choose a PNG, JPEG, or WebP image.'
          : '请选择 PNG、JPEG 或 WebP 图片。'
      }
      if (error.code === 'file_too_large') {
        return english
          ? 'The image must be no larger than 1 MB.'
          : '图片大小不能超过 1 MB。'
      }
      if (error.code === 'upload_failed') {
        return english
          ? 'The profile picture could not be saved to your account.'
          : '头像无法保存到当前账号。'
      }
    }
    if (error instanceof ApiRequestError) {
      if (error.status === 413) {
        return english
          ? 'The image must be no larger than 1 MB.'
          : '图片大小不能超过 1 MB。'
      }
      if (error.status === 415) {
        return english
          ? 'Choose a PNG, JPEG, or WebP image.'
          : '请选择 PNG、JPEG 或 WebP 图片。'
      }
      if (error.status === 422) {
        return english ? 'The image could not be read.' : '无法读取这张图片。'
      }
      return english
        ? 'The profile picture could not be saved. Try again.'
        : '头像保存失败，请稍后重试。'
    }
    return english ? 'The image could not be read.' : '无法读取这张图片。'
  }

  async function selectAvatar(file: File | undefined): Promise<void> {
    if (!file) return
    setAvatarError(null)
    setIsReadingAvatar(true)
    let previewUrl: string | null = null
    try {
      validateUserAvatarFile(file)
      if (typeof URL.createObjectURL === 'function') {
        previewUrl = URL.createObjectURL(file)
        setUserAvatarOverride(user.user_id, previewUrl)
      }
      const saved = await uploadCurrentUserAvatar(file)
      setUserAvatarOverride(user.user_id, saved.avatar_url)
      removeLegacyUserAvatar(user.user_id)
    } catch (error) {
      if (avatarUrl) {
        setUserAvatarOverride(user.user_id, avatarUrl)
      } else {
        clearUserAvatarOverride(user.user_id)
      }
      setAvatarError(avatarErrorMessage(error))
    } finally {
      if (previewUrl) URL.revokeObjectURL(previewUrl)
      setIsReadingAvatar(false)
    }
  }

  useEffect(() => {
    if (user.auth_kind !== 'session' || user.avatar_url) return
    const legacyAvatar = readLegacyUserAvatar(user.user_id)
    if (!legacyAvatar) return

    let cancelled = false
    const timer = window.setTimeout(() => {
      if (cancelled) return
      let legacyFile: File
      try {
        legacyFile = legacyUserAvatarToFile(legacyAvatar)
      } catch {
        removeLegacyUserAvatar(user.user_id)
        return
      }
      setIsReadingAvatar(true)
      void uploadCurrentUserAvatar(legacyFile)
        .then((saved) => {
          if (cancelled) return
          setUserAvatarOverride(user.user_id, saved.avatar_url)
          removeLegacyUserAvatar(user.user_id)
        })
        .catch(() => {
          if (cancelled) return
          setAvatarError(english
            ? 'The existing browser profile picture could not be synced.'
            : '当前浏览器中的旧头像暂时无法同步到账号。')
        })
        .finally(() => {
          if (!cancelled) setIsReadingAvatar(false)
        })
    }, 0)

    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [english, user.auth_kind, user.avatar_url, user.user_id])

  return (
    <SettingsPanel
      title={english ? 'Profile' : '个人资料'}
      description={english
        ? 'Your name and email follow your sign-in identity. Your profile picture is saved to your account and synced across devices.'
        : '显示名称与邮箱跟随登录身份；头像会保存到账号并跨设备同步。'}
    >
      <div className="settings-panel__profile">
        <input
          ref={avatarInputRef}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          onChange={(event) => {
            const file = event.currentTarget.files?.[0]
            event.currentTarget.value = ''
            void selectAvatar(file)
          }}
        />
        <button
          className="settings-panel__avatar"
          type="button"
          aria-label={isReadingAvatar
            ? (english ? 'Reading profile picture' : '正在读取头像')
            : avatarUrl
              ? (english ? 'Change profile picture' : '更换头像')
              : (english ? 'Upload profile picture' : '上传头像')}
          title={english ? 'Click to change profile picture' : '点击更换头像'}
          disabled={isReadingAvatar}
          onClick={() => avatarInputRef.current?.click()}
        >
          <span className="settings-panel__avatar-media" aria-hidden="true">
            {avatarUrl ? (
              <img src={avatarUrl} alt="" />
            ) : (
              initial?.toLocaleUpperCase(language) ?? (english ? 'U' : '用')
            )}
          </span>
          <span className="settings-panel__avatar-edit" aria-hidden="true">
            <Pencil size={16} strokeWidth={1.8} />
          </span>
        </button>
        <div className="settings-panel__profile-copy">
          <strong>{displayName}</strong>
          {user.email?.trim() && <span>{user.email}</span>}
        </div>
      </div>

      {avatarError && (
        <p className="settings-panel__profile-error" role="alert">
          {avatarError}
        </p>
      )}
    </SettingsPanel>
  )
}

function AppearanceSettings({
  language,
}: {
  language: LanguagePreference
}) {
  const english = language === 'en-US'
  const [theme, setTheme] = useState<ThemePreference>(() => readStoredTheme())
  const [accent, setAccent] = useState<AccentPreference>(() =>
    readAccentPreference(),
  )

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
    <SettingsPanel
      title={english ? 'Appearance' : '外观'}
      description={english
        ? 'These choices are saved only in this browser.'
        : '只存在这台设备的浏览器里，不会同步给其他成员。'}
    >
      <div className="settings-panel__row">
          <div className="settings-panel__copy">
            <strong>{english ? 'Theme' : '主题'}</strong>
            <span>
              {english
                ? 'Use light, dark, or your system setting.'
                : '选择浅色、深色或跟随系统。'}
            </span>
          </div>
          <div
            className="settings-panel__segmented"
            role="group"
            aria-label={english ? 'Theme' : '主题'}
          >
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
                  <span>{english ? option.labelEn : option.label}</span>
                </button>
              )
            })}
          </div>
      </div>

      <div className="settings-panel__row">
          <div className="settings-panel__copy">
            <strong>{english ? 'Accent color' : '强调色'}</strong>
            <span className="settings-panel__accent-current">
              <i aria-hidden="true" />
              {english ? 'Current: ' : '当前：'}
              {english
                ? accentOptions.find((option) => option.value === accent)?.labelEn
                : accentOptions.find((option) => option.value === accent)?.label}
            </span>
          </div>
          <div
            className="settings-panel__accents"
            role="group"
            aria-label={english ? 'Accent color' : '强调色'}
          >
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
                  aria-label={english
                    ? `Accent: ${option.labelEn}`
                    : `强调色：${option.label}`}
                  aria-pressed={isCurrent}
                  title={english ? option.labelEn : option.label}
                  onClick={() => selectAccent(option.value)}
                >
                  <span aria-hidden="true" />
                </button>
              )
            })}
          </div>
      </div>
    </SettingsPanel>
  )
}

function LanguageSettings({
  language,
}: {
  language: LanguagePreference
}) {
  const english = language === 'en-US'
  const [isLanguageDialogOpen, setIsLanguageDialogOpen] = useState(false)

  return (
    <>
      <SettingsPanel
        title={english ? 'Language' : '语言'}
        description={english
          ? 'Choose the language used across the workspace interface.'
          : '选择整个工作区界面使用的语言。'}
      >
        <button
          className="settings-panel__action"
          type="button"
          onClick={() => setIsLanguageDialogOpen(true)}
        >
          <Languages aria-hidden="true" size={17} strokeWidth={1.8} />
          <span>
            <strong>{english ? 'Interface language' : '界面语言'}</strong>
            <small>{english ? 'Current: English' : '当前：简体中文'}</small>
          </span>
          <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
        </button>
      </SettingsPanel>

      {isLanguageDialogOpen && (
        <LanguageDialog
          value={language}
          onChange={(next) => {
            writeLanguagePreference(next)
          }}
          onClose={() => setIsLanguageDialogOpen(false)}
        />
      )}
    </>
  )
}

function SecuritySettings({
  language,
}: {
  language: LanguagePreference
}) {
  const english = language === 'en-US'
  const [isSecurityPanelOpen, setIsSecurityPanelOpen] = useState(false)

  return (
    <>
      <SettingsPanel
        title={english ? 'Account and sign-in' : '账号与登录'}
        description={english
          ? 'Manage the third-party identities linked to this account.'
          : '密码由登录方式本身管理；这里只处理第三方身份的绑定关系。'}
      >
        <button
          className="settings-panel__action"
          type="button"
          onClick={() => setIsSecurityPanelOpen(true)}
        >
          <ShieldCheck aria-hidden="true" size={17} strokeWidth={1.8} />
          <span>
            <strong>{english ? 'Sign-in methods' : '账号与登录方式'}</strong>
            <small>
              {english
                ? 'Link or unlink third-party identities'
                : '绑定或解绑飞书、钉钉、微信等第三方身份'}
            </small>
          </span>
          <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
        </button>
      </SettingsPanel>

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
  language,
}: {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
  language: LanguagePreference
}) {
  const english = language === 'en-US'
  const environment = readEnvironment()
  const versionTime = environment.VITE_ARTIFEX_VERSION_TIME
  const isPreview = environment.VITE_ARTIFEX_PREVIEW_MODE === 'mock'

  return (
    <>
      <SettingsPanel title={english ? 'Build' : '构建'}>
        <dl className="settings-panel__facts">
          <div>
            <dt>{english ? 'Build time' : '构建时间'}</dt>
            <dd>
              {versionTime
                ? formatVersionTimestamp(versionTime)
                : (english ? 'Unknown' : '时间未知')}
            </dd>
          </div>
          <div>
            <dt>{english ? 'Runtime mode' : '运行模式'}</dt>
            <dd>{environment.MODE ?? (english ? 'Unknown' : '未知')}</dd>
          </div>
          <div>
            <dt>{english ? 'Data source' : '数据来源'}</dt>
            <dd>
              {isPreview
                ? (english ? 'Local preview (mock data)' : '本地预览（mock 数据）')
                : (english ? 'Backend service' : '后端服务')}
            </dd>
          </div>
        </dl>
        {isPreview && (
          <p className="settings-panel__notice" role="note">
            {english
              ? 'This preview uses local mock data. Changes will not reach a real workspace.'
              : '当前界面读的是本地 mock 数据，任何写操作都不会进入真实工作区。'}
          </p>
        )}
      </SettingsPanel>

      <SettingsPanel title={english ? 'Current identity' : '当前身份'}>
        <dl className="settings-panel__facts">
          <div>
            <dt>{english ? 'Account' : '账号'}</dt>
            <dd>{user.email?.trim() || user.display_name}</dd>
          </div>
          <div>
            <dt>{english ? 'Workspace' : '工作区'}</dt>
            <dd>{currentWorkspace.workspace_name}</dd>
          </div>
          <div>
            <dt>{english ? 'Organization' : '组织'}</dt>
            <dd>{currentWorkspace.organization_name}</dd>
          </div>
          <div>
            <dt>{english ? 'Role' : '角色'}</dt>
            <dd>
              {english
                ? ({
                    owner: 'Owner',
                    admin: 'Administrator',
                    data_manager: 'Data manager',
                    reviewer: 'Reviewer',
                    analyst: 'Analyst',
                    viewer: 'Viewer',
                  }[currentWorkspace.role] ?? currentWorkspace.role)
                : (workspaceRoleLabels[currentWorkspace.role]
                    ?? currentWorkspace.role)}
            </dd>
          </div>
          <div>
            <dt>{english ? 'Accessible workspaces' : '可访问工作区'}</dt>
            <dd>
              {english ? user.workspaces.length : `${user.workspaces.length} 个`}
            </dd>
          </div>
        </dl>
      </SettingsPanel>
    </>
  )
}
