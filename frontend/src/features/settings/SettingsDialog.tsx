import { useEffect, useId, useRef, useState } from 'react'
import {
  BriefcaseBusiness,
  Check,
  ChevronRight,
  CircleHelp,
  Code2,
  Globe2,
  Languages,
  LockKeyhole,
  Monitor,
  Moon,
  Search,
  Settings2,
  ShieldCheck,
  Sun,
  UserRound,
  X,
} from 'lucide-react'

import {
  applyThemePreference,
  readStoredTheme,
  writeStoredTheme,
  type ThemePreference,
} from '../../components/shell/theme'
import type { CurrentUser } from '../auth/api'
import {
  applyAccentPreference,
  readAccentPreference,
  readLanguagePreference,
  writeAccentPreference,
  writeLanguagePreference,
  type AccentPreference,
  type LanguagePreference,
} from './settingsPreferences'
import './SettingsDialog.css'

const languageOptions: Array<{
  value: LanguagePreference
  label: string
  description: string
}> = [
  {
    value: 'zh-CN',
    label: '简体中文',
    description: '使用中文显示工作区界面',
  },
  {
    value: 'en-US',
    label: 'English',
    description: 'Use English for the workspace interface',
  },
]

const settingsSections = [
  { id: 'general', label: '常规', icon: Settings2 },
  { id: 'account', label: '账户', icon: UserRound },
  { id: 'privacy', label: '隐私', icon: LockKeyhole },
  { id: 'workspace', label: '工作区', icon: BriefcaseBusiness },
  { id: 'about', label: '关于', icon: CircleHelp },
] as const

type SettingsSection = (typeof settingsSections)[number]['id']

const themeOptions: Array<{
  value: ThemePreference
  label: string
  icon: typeof Monitor
}> = [
  { value: 'system', label: '跟随系统', icon: Monitor },
  { value: 'light', label: '浅色', icon: Sun },
  { value: 'dark', label: '深色', icon: Moon },
]

const accentOptions: Array<{
  value: AccentPreference
  label: string
}> = [
  { value: 'graphite', label: '石墨' },
  { value: 'blue', label: '蓝色' },
  { value: 'forest', label: '森林' },
  { value: 'violet', label: '紫罗兰' },
]

export type LanguageDialogProps = {
  value: LanguagePreference
  onChange: (value: LanguagePreference) => void
  onClose: () => void
}

export function LanguageDialog({
  value,
  onChange,
  onClose,
}: LanguageDialogProps) {
  const titleId = useId()

  return (
    <div
      className="settings-language-dialog__backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.preventDefault()
          onClose()
        }
      }}
    >
      <article
        className="settings-language-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <header className="settings-language-dialog__header">
          <span className="settings-language-dialog__icon" aria-hidden="true">
            <Languages size={17} strokeWidth={1.8} />
          </span>
          <div>
            <p>界面语言</p>
            <h2 id={titleId}>选择语言</h2>
          </div>
          <button
            className="settings-language-dialog__close"
            type="button"
            aria-label="关闭语言选择"
            onClick={onClose}
          >
            <X aria-hidden="true" size={17} strokeWidth={1.8} />
          </button>
        </header>

        <div className="settings-language-dialog__options">
          {languageOptions.map((option) => {
            const isCurrent = option.value === value
            return (
              <button
                key={option.value}
                className={[
                  'settings-language-dialog__option',
                  isCurrent ? 'is-current' : '',
                ]
                  .filter(Boolean)
                  .join(' ')}
                type="button"
                aria-pressed={isCurrent}
                onClick={() => {
                  onChange(option.value)
                  onClose()
                }}
              >
                <span className="settings-language-dialog__option-icon" aria-hidden="true">
                  <Globe2 size={17} strokeWidth={1.8} />
                </span>
                <span className="settings-language-dialog__option-copy">
                  <strong>{option.label}</strong>
                  <small>{option.description}</small>
                </span>
                {isCurrent && (
                  <Check
                    className="settings-language-dialog__option-check"
                    aria-hidden="true"
                    size={17}
                    strokeWidth={2}
                  />
                )}
              </button>
            )
          })}
        </div>

        <p className="settings-language-dialog__note">
          语言偏好会保存在当前浏览器中；完整词条适配将在后续版本继续补齐。
        </p>
      </article>
    </div>
  )
}

export type SettingsDialogProps = {
  user: CurrentUser
  onClose: () => void
  onOpenAccountSecurity: () => void
  onLanguageChange?: (value: LanguagePreference) => void
}

export function SettingsDialog({
  user,
  onClose,
  onOpenAccountSecurity,
  onLanguageChange,
}: SettingsDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [activeSection, setActiveSection] =
    useState<SettingsSection>('general')
  const [themePreference, setThemePreference] = useState<ThemePreference>(() =>
    readStoredTheme(),
  )
  const [accentPreference, setAccentPreference] = useState<AccentPreference>(() =>
    readAccentPreference(),
  )
  const [language, setLanguage] = useState<LanguagePreference>(() =>
    readLanguagePreference(),
  )
  const [isLanguageDialogOpen, setIsLanguageDialogOpen] = useState(false)

  const displayName = user.display_name.trim() || user.email?.trim() || 'ARTIFEX 用户'
  const [initial] = Array.from(displayName)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [])

  useEffect(() => {
    applyThemePreference(themePreference)
    writeStoredTheme(themePreference)
  }, [themePreference])

  useEffect(() => {
    applyAccentPreference(accentPreference)
    writeAccentPreference(accentPreference)
  }, [accentPreference])

  function closeDialog() {
    dialogRef.current?.close()
  }

  function renderGeneralSection() {
    return (
      <>
        <SettingsSectionHeading
          title="个人资料"
          description="这些信息只用于展示当前工作区身份。"
        />

        <section className="settings-dialog__panel" aria-label="个人资料">
          <div className="settings-dialog__profile">
            <span className="settings-dialog__profile-avatar" aria-hidden="true">
              {initial?.toLocaleUpperCase('zh-CN') ?? '用'}
            </span>
            <div>
              <strong>{displayName}</strong>
              {user.email?.trim() && <span>{user.email}</span>}
            </div>
          </div>
          <div className="settings-dialog__read-only-row">
            <span>显示名称</span>
            <strong>{displayName}</strong>
          </div>
        </section>

        <SettingsSectionHeading
          title="偏好设置"
          description="调整工作区的显示方式与界面语言。"
        />

        <section className="settings-dialog__panel settings-dialog__panel--preferences">
          <div className="settings-dialog__setting-row">
            <div className="settings-dialog__setting-copy">
              <strong>外观</strong>
              <span>选择浅色、深色或跟随系统。</span>
            </div>
            <div className="settings-dialog__segmented" role="group" aria-label="外观">
              {themeOptions.map((option) => {
                const Icon = option.icon
                const isCurrent = option.value === themePreference
                return (
                  <button
                    key={option.value}
                    className={isCurrent ? 'is-current' : undefined}
                    type="button"
                    aria-pressed={isCurrent}
                    title={option.label}
                    onClick={() => setThemePreference(option.value)}
                  >
                    <Icon aria-hidden="true" size={15} strokeWidth={1.8} />
                    <span>{option.label}</span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="settings-dialog__setting-row">
            <div className="settings-dialog__setting-copy">
              <strong>强调色</strong>
              <span>用于链接、焦点环和少量交互提示。</span>
            </div>
            <div className="settings-dialog__accent-options" role="group" aria-label="强调色">
              {accentOptions.map((option) => {
                const isCurrent = option.value === accentPreference
                return (
                  <button
                    key={option.value}
                    className={[
                      'settings-dialog__accent',
                      'settings-dialog__accent--' + option.value,
                      isCurrent ? 'is-current' : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                    type="button"
                    aria-label={'强调色：' + option.label}
                    aria-pressed={isCurrent}
                    title={option.label}
                    onClick={() => setAccentPreference(option.value)}
                  >
                    <span aria-hidden="true" />
                  </button>
                )
              })}
            </div>
          </div>

          <button
            className="settings-dialog__setting-row settings-dialog__setting-row--button"
            type="button"
            onClick={() => setIsLanguageDialogOpen(true)}
          >
            <span className="settings-dialog__setting-icon" aria-hidden="true">
              <Languages size={17} strokeWidth={1.8} />
            </span>
            <span className="settings-dialog__setting-copy">
              <strong>界面语言</strong>
              <span>当前：{language === 'en-US' ? 'English' : '简体中文'}</span>
            </span>
            <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
          </button>
        </section>

        <SettingsSectionHeading
          title="交互"
          description="保留一组轻量的工作台行为开关，后续继续扩展。"
        />
        <section className="settings-dialog__panel">
          <div className="settings-dialog__setting-row">
            <div className="settings-dialog__setting-copy">
              <strong>减少动效</strong>
              <span>尊重系统的减少动效偏好。</span>
            </div>
            <span className="settings-dialog__preview-badge">跟随系统</span>
          </div>
        </section>
      </>
    )
  }

  function renderAccountSection() {
    return (
      <>
        <SettingsSectionHeading
          title="账户"
          description="管理当前账号与可用的登录方式。"
        />
        <section className="settings-dialog__panel">
          <div className="settings-dialog__setting-row">
            <div className="settings-dialog__setting-copy">
              <strong>{displayName}</strong>
              {user.email?.trim() && <span>{user.email}</span>}
            </div>
            <span className="settings-dialog__preview-badge">已登录</span>
          </div>
          <button
            className="settings-dialog__action-row"
            type="button"
            onClick={() => {
              dialogRef.current?.close()
              onOpenAccountSecurity()
            }}
          >
            <ShieldCheck aria-hidden="true" size={17} strokeWidth={1.8} />
            <span>
              <strong>账号与登录方式</strong>
              <small>绑定或解绑第三方登录身份</small>
            </span>
            <ChevronRight aria-hidden="true" size={16} strokeWidth={1.8} />
          </button>
        </section>
      </>
    )
  }

  function renderPlaceholderSection(
    icon: typeof LockKeyhole,
    title: string,
    description: string,
  ) {
    const Icon = icon
    return (
      <>
        <SettingsSectionHeading
          title={title}
          description={description}
        />
        <section className="settings-dialog__empty-section">
          <span aria-hidden="true">
            <Icon size={20} strokeWidth={1.8} />
          </span>
          <strong>此分区已预留</strong>
          <p>第一版先完成界面和入口，具体能力将在后续接入真实配置。</p>
        </section>
      </>
    )
  }

  return (
    <dialog
      ref={dialogRef}
      className="settings-dialog"
      aria-label="设置"
      onClick={(event) => {
        if (event.target === event.currentTarget) closeDialog()
      }}
      onCancel={(event) => {
        event.preventDefault()
        closeDialog()
      }}
      onClose={onClose}
    >
      <article className="settings-dialog__surface">
        <header className="settings-dialog__header">
          <label className="settings-dialog__search">
            <Search aria-hidden="true" size={16} strokeWidth={1.8} />
            <span className="sr-only">搜索设置</span>
            <input type="search" placeholder="搜索设置" />
          </label>
          <button
            className="settings-dialog__close"
            type="button"
            aria-label="关闭设置"
            onClick={closeDialog}
          >
            <X aria-hidden="true" size={18} strokeWidth={1.8} />
          </button>
        </header>

        <div className="settings-dialog__body">
          <nav className="settings-dialog__nav" aria-label="设置分类">
            <p>设置</p>
            {settingsSections.map((section) => {
              const Icon = section.icon
              const isCurrent = section.id === activeSection
              return (
                <button
                  key={section.id}
                  className={isCurrent ? 'is-current' : undefined}
                  type="button"
                  aria-current={isCurrent ? 'page' : undefined}
                  onClick={() => setActiveSection(section.id)}
                >
                  <Icon aria-hidden="true" size={16} strokeWidth={1.8} />
                  <span>{section.label}</span>
                </button>
              )
            })}
            <div className="settings-dialog__nav-divider" />
            <p>开发</p>
            <button type="button" onClick={() => setActiveSection('about')}>
              <Code2 aria-hidden="true" size={16} strokeWidth={1.8} />
              <span>开发者</span>
            </button>
          </nav>

          <main className="settings-dialog__content">
            {activeSection === 'general' && renderGeneralSection()}
            {activeSection === 'account' && renderAccountSection()}
            {activeSection === 'privacy' &&
              renderPlaceholderSection(
                LockKeyhole,
                '隐私',
                '查看数据访问和本地偏好相关的说明。',
              )}
            {activeSection === 'workspace' &&
              renderPlaceholderSection(
                BriefcaseBusiness,
                '工作区',
                '工作区成员、权限和服务配置仍由工作区管理页负责。',
              )}
            {activeSection === 'about' &&
              renderPlaceholderSection(
                CircleHelp,
                '关于',
                '查看 ARTIFEX 当前版本和本地运行信息。',
              )}
          </main>
        </div>
      </article>

      {isLanguageDialogOpen && (
        <LanguageDialog
          value={language}
          onChange={(nextLanguage) => {
            setLanguage(nextLanguage)
            writeLanguagePreference(nextLanguage)
            onLanguageChange?.(nextLanguage)
          }}
          onClose={() => setIsLanguageDialogOpen(false)}
        />
      )}
    </dialog>
  )
}

function SettingsSectionHeading({
  title,
  description,
}: {
  title: string
  description: string
}) {
  return (
    <header className="settings-dialog__section-heading">
      <h2>{title}</h2>
      <p>{description}</p>
    </header>
  )
}
