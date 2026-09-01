import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import {
  Activity,
  Bell,
  Bot,
  ChevronDown,
  Copy,
  Database,
  RefreshCw,
  Settings2,
  X,
} from 'lucide-react'
import type {
  AgentModelOption,
  AgentNotificationDeliveryCapabilities,
  AgentRun,
  AgentRuntimeComponent,
  AgentRuntimeReadiness,
  AgentSessionConfigurationInput,
  AgentStreamStatus,
} from '../../agent/types'
import { getAgentStreamStatusLabel } from '../../agent/agentLogic'
import { Button } from '../ui/atoms'
import { Menu } from '../ui/Menu'
import type { MenuSection } from '../ui/Menu'
import {
  agentEffortDescription,
  agentEffortLabel,
  agentStreamStatusLabel,
  useAgentWorkbenchLanguage,
} from '../i18n'
import {
  getBrowserNotificationPermission,
  playAgentNotificationTone,
  type BrowserNotificationPermission,
} from '../notifications'
import {
  disableAgentPushNotifications,
  enableAgentPushNotifications,
  supportsAgentPushNotifications,
} from '../pushNotifications'
import {
  effortDescriptions,
  effortLabels,
  type WorkbenchSettings,
} from './workbenchSettings'
import './settings.css'

function configurationKey(
  configuration: AgentSessionConfigurationInput | null,
  availableModels: AgentModelOption[],
  configurationError: string | null,
): string {
  return JSON.stringify({
    configuration,
    models: availableModels.map((model) => ({
      id: model.id,
      efforts: model.supported_reasoning_efforts,
    })),
    configurationError,
  })
}

function normalizeConfiguration(
  configuration: AgentSessionConfigurationInput | null,
  availableModels: AgentModelOption[],
): AgentSessionConfigurationInput | null {
  if (configuration === null || configuration.reasoning_effort === null) {
    return configuration
  }
  const model = availableModels.find((option) => option.id === configuration.model)
  if (!model || model.supported_reasoning_efforts.includes(configuration.reasoning_effort)) {
    return configuration
  }
  return { ...configuration, reasoning_effort: null }
}

export type SettingsPanelProps = {
  settings: WorkbenchSettings
  onChange: (settings: WorkbenchSettings) => void
  readiness: AgentRuntimeReadiness | null
  readinessError: string | null
  readinessCheckedAt: string | null
  streamStatus: AgentStreamStatus
  run: AgentRun | null
  configuration: AgentSessionConfigurationInput | null
  availableModels: AgentModelOption[]
  preferenceSync: {
    loaded: boolean
    saving: boolean
    error: string | null
    updatedAt: string | null
  }
  onRefreshPreferences: () => void
  isConfigurationLoading: boolean
  isConfigurationSaving: boolean
  configurationError: string | null
  configurationPersisted: boolean
  canEditConfiguration: boolean
  onSaveConfiguration: (
    configuration: AgentSessionConfigurationInput,
  ) => Promise<boolean>
  onRefreshReadiness: () => void
  onRequestNotificationPermission: () => Promise<boolean>
  notificationCapabilities: AgentNotificationDeliveryCapabilities | null
  canStartFreshSession: boolean
  onStartFreshSession: () => void
  onResetLayout: () => void
  onClose: () => void
}

type SettingsSection =
  | 'general'
  | 'model'
  | 'notifications'
  | 'runtime'
  | 'context'

const runtimeComponents: AgentRuntimeComponent[] = [
  'agent_worker',
  'postgres_checkpointer',
  'run_lease',
]

type SettingsSelectProps = {
  ariaLabel: string
  label: string
  sections: MenuSection[]
  selectedId: string
  disabled: boolean
  onSelect: (id: string) => void
}

/**
 * 设置页选择器不能用原生 select：Windows 会把展开层画成蓝白系统菜单，
 * 绕过工作台的亮/暗色令牌。这里复用 Composer 同一套 Menu，交互和主题保持一致。
 */
function SettingsSelect({
  ariaLabel,
  label,
  sections,
  selectedId,
  disabled,
  onSelect,
}: SettingsSelectProps) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement | null>(null)

  function changeOpen(next: boolean): void {
    setOpen(next)
    if (!next) trigger.current?.focus()
  }

  return (
    <Menu
      className="dsh-settings-select"
      open={open}
      onOpenChange={changeOpen}
      sections={sections}
      selectedId={selectedId}
      onSelect={(id) => {
        setOpen(false)
        onSelect(id)
        trigger.current?.focus()
      }}
      align="end"
      side="bottom"
      width={264}
      anchor={(
        <button
          ref={trigger}
          type="button"
          className="dsh-settings__select-trigger"
          aria-label={ariaLabel}
          aria-haspopup="menu"
          aria-expanded={open}
          disabled={disabled}
          onClick={() => setOpen((current) => !current)}
        >
          <span className="dsh-settings__select-label">{label}</span>
          <ChevronDown
            className="dsh-settings__select-chevron"
            size={14}
            strokeWidth={1.8}
            aria-hidden="true"
          />
        </button>
      )}
    />
  )
}

/**
 * 设置面板。
 *
 * 做成铺满工作台方框的接管面板而不是弹窗：设置项够多，弹窗会一直滚，而且这一页
 * 本来就是「一次做一件事」的节奏。它盖住的是工作台，不是全站的顶栏与导航——
 * 换工作区、切页面这些逃生口必须一直在。
 *
 * 主题由全站设置统一管理（components/shell/theme.ts），这里不再提供重复入口。
 */
export function SettingsPanel(props: SettingsPanelProps) {
  const [activeSection, setActiveSection] = useState<SettingsSection>('general')
  /*
   * A conflict refresh replaces the server snapshot and error. Keying the
   * stateful form to both values discards the stale draft without a
   * setState-in-effect cascade, so the next edit always starts from the
   * revision that useAgentConfiguration just recovered.
   */
  const key = configurationKey(
    props.configuration,
    props.availableModels,
    props.configurationError,
  )
  return (
    <SettingsPanelContent
      key={key}
      {...props}
      activeSection={activeSection}
      setActiveSection={setActiveSection}
    />
  )
}

function SettingsPanelContent({
  settings,
  onChange,
  readiness,
  readinessError,
  readinessCheckedAt,
  streamStatus,
  run,
  configuration,
  availableModels,
  preferenceSync,
  onRefreshPreferences,
  isConfigurationLoading,
  isConfigurationSaving,
  configurationError,
  configurationPersisted,
  canEditConfiguration,
  onSaveConfiguration,
  onRefreshReadiness,
  onRequestNotificationPermission,
  notificationCapabilities,
  canStartFreshSession,
  onStartFreshSession,
  onResetLayout,
  onClose,
  activeSection,
  setActiveSection,
}: SettingsPanelProps & {
  activeSection: SettingsSection
  setActiveSection: (section: SettingsSection) => void
}) {
  const { language, text } = useAgentWorkbenchLanguage()
  const [draft, setDraft] = useState<AgentSessionConfigurationInput | null>(() =>
    normalizeConfiguration(configuration, availableModels),
  )
  const [diagnosticsCopyState, setDiagnosticsCopyState] = useState<
    'idle' | 'copied' | 'failed'
  >('idle')

  // Escape 关闭：这是接管型面板的通用逃生口。
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent): void => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const readinessTone =
    readiness === null ? undefined : readiness.accepts_runs ? 'good' : 'bad'
  const notificationPermission: BrowserNotificationPermission =
    getBrowserNotificationPermission()
  const selectedModel = useMemo(
    () => availableModels.find((option) => option.id === draft?.model) ?? null,
    [availableModels, draft?.model],
  )
  const supportedEfforts = useMemo(
    () => selectedModel?.supported_reasoning_efforts ?? [],
    [selectedModel],
  )
  const modelSections = useMemo<MenuSection[]>(() => {
    const currentUnavailable =
      draft !== null
      && !availableModels.some((option) => option.id === draft.model)
        ? [{
            id: draft.model,
            label: language === 'en-US' ? `${draft.model} (unavailable)` : `${draft.model}（当前不可用）`,
            description: text('服务端允许列表中已不存在该模型', 'This model is no longer in the service allowlist'),
            disabled: true,
          }]
        : []
    return [{
      heading: text('运行模型', 'Run model'),
      items: [
        ...currentUnavailable,
        ...availableModels.map((option) => ({
          id: option.id,
          label: option.label,
          description: language === 'en-US'
            ? `Supports ${option.supported_reasoning_efforts.length} reasoning levels`
            : `支持 ${option.supported_reasoning_efforts.length} 个推理档位`,
        })),
      ],
    }]
  }, [availableModels, draft, language, text])
  const effortSections = useMemo<MenuSection[]>(() => [{
    heading: text('推理档位', 'Reasoning effort'),
    items: [
      {
        id: '',
        label: agentEffortLabel('', language, effortLabels['']),
        description: agentEffortDescription('', language, effortDescriptions['']),
      },
      ...supportedEfforts.map((effort) => ({
        id: effort,
        label: agentEffortLabel(effort, language, effortLabels[effort]),
        description: agentEffortDescription(effort, language, effortDescriptions[effort]),
      })),
    ],
  }], [language, supportedEfforts, text])
  const dirty =
    draft !== null
    && configuration !== null
    && JSON.stringify(draft) !== JSON.stringify(configuration)
  const controlsDisabled =
    !canEditConfiguration
    || isConfigurationLoading
    || isConfigurationSaving
    || draft === null
  const effortDescription =
    draft?.reasoning_effort === null || draft?.reasoning_effort === undefined
      ? agentEffortDescription('', language, effortDescriptions[''])
      : agentEffortDescription(
          draft.reasoning_effort,
          language,
          effortDescriptions[draft.reasoning_effort],
        )
  const runModel = run?.effective_model ?? run?.requested_model ?? null
  const runtimeComponentLabels: Record<AgentRuntimeComponent, string> = {
    agent_worker: text('智能体执行器', 'Agent worker'),
    postgres_checkpointer: text('数据库检查点', 'Postgres checkpointer'),
    run_lease: text('运行租约', 'Run lease'),
  }
  const sectionItems = [
    { id: 'general', label: text('工作台', 'Workspace'), icon: Settings2 },
    { id: 'model', label: text('模型与推理', 'Model & reasoning'), icon: Bot },
    { id: 'notifications', label: text('运行通知', 'Run notifications'), icon: Bell },
    { id: 'runtime', label: text('运行环境', 'Runtime environment'), icon: Activity },
    { id: 'context', label: text('上下文与记忆', 'Context & memory'), icon: Database },
  ] satisfies Array<{
    id: SettingsSection
    label: string
    icon: typeof Settings2
  }>
  const sectionTitle = sectionItems.find((item) => item.id === activeSection)?.label
    ?? text('Agent 设置', 'Agent settings')

  function changeModel(modelId: string): void {
    const model = availableModels.find((option) => option.id === modelId)
    if (!draft || !model) return
    const effort = draft.reasoning_effort
    setDraft({
      ...draft,
      model: model.id,
      reasoning_effort:
        effort !== null && !model.supported_reasoning_efforts.includes(effort)
          ? null
          : effort,
    })
  }

  function resetConfiguration(): void {
    setDraft(normalizeConfiguration(configuration, availableModels))
  }

  async function saveConfiguration(): Promise<void> {
    if (!draft) return
    const saved = await onSaveConfiguration(draft)
    if (!saved) {
      // Revision conflicts are recovered by the parent hook. The keyed remount
      // picks up a changed snapshot; this fallback also handles a revision-only
      // conflict whose configuration values happen to be identical.
      resetConfiguration()
    }
  }

  function updateNotification(
    key: keyof WorkbenchSettings['notifications'],
    value: boolean,
  ): void {
    onChange({
      ...settings,
      notifications: { ...settings.notifications, [key]: value },
    })
  }

  async function toggleDesktopNotifications(): Promise<void> {
    if (settings.notifications.desktop) {
      void disableAgentPushNotifications()
      onChange({
        ...settings,
        notifications: {
          ...settings.notifications,
          desktop: false,
          webPush: false,
        },
      })
      return
    }
    const granted = await onRequestNotificationPermission()
    if (!granted) return
    const publicKey = notificationCapabilities?.web_push_public_key
    const webPush = Boolean(
      notificationCapabilities?.web_push_enabled
      && publicKey
      && supportsAgentPushNotifications()
      && await enableAgentPushNotifications(publicKey),
    )
    onChange({
      ...settings,
      notifications: {
        ...settings.notifications,
        desktop: true,
        webPush,
      },
    })
  }

  async function copyDiagnostics(): Promise<void> {
    const componentLines = readiness?.components.map((component) =>
      [
        `${component.component}: ${component.ready ? 'ready' : 'not_ready'}`,
        `version=${component.version ?? 'unknown'}`,
        `reason=${component.reason_code ?? 'none'}`,
        `detail=${component.detail ?? 'none'}`,
      ].join(', '),
    ) ?? runtimeComponents.map((component) => `${component}: unknown`)
    const payload = [
      'ARTIFEX Agent diagnostics',
      `checked_at: ${readiness?.checked_at ?? readinessCheckedAt ?? 'unknown'}`,
      `backend_version: ${readiness?.backend_version ?? 'unknown'}`,
      `node: ${readiness?.node ?? 'unknown'}`,
      `accepts_runs: ${readiness?.accepts_runs ?? 'unknown'}`,
      `event_channel: ${streamStatus}`,
      ...componentLines,
      readinessError ? `readiness_error: ${readinessError}` : null,
    ].filter((line): line is string => line !== null).join('\n')
    try {
      await navigator.clipboard.writeText(payload)
      setDiagnosticsCopyState('copied')
    } catch {
      setDiagnosticsCopyState('failed')
    }
  }

  const preferenceSyncLabel = preferenceSync.error
    ? language === 'en-US'
      ? `Sync failed: ${preferenceSync.error}`
      : `同步失败：${preferenceSync.error}`
    : !preferenceSync.loaded
      ? text('正在读取服务端设置…', 'Loading service settings…')
      : preferenceSync.saving
        ? text('正在同步到所有设备…', 'Syncing to all devices…')
        : preferenceSync.updatedAt
          ? text('已同步到所有设备。', 'Synced across devices.')
          : text('使用服务端默认设置。', 'Using service defaults.')

  return (
    <div
      className="dsh-settings"
      onKeyDown={(event: KeyboardEvent<HTMLDivElement>) => {
        if (event.key === 'Escape') onClose()
      }}
    >
      <button
        type="button"
        className="dsh-settings__mask"
        aria-label={text('关闭 Agent 设置', 'Close Agent settings')}
        onClick={onClose}
      />
      <div
        className="dsh-settings__panel"
        role="dialog"
        aria-modal="true"
        aria-label={text('Agent 设置', 'Agent settings')}
      >
        <aside className="dsh-settings__nav">
          <h1 className="dsh-settings__nav-title">{text('Agent 设置', 'Agent settings')}</h1>
          <nav className="dsh-settings__nav-list" aria-label={text('Agent 设置分类', 'Agent settings categories')}>
            {sectionItems.map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.id}
                  type="button"
                  className="dsh-settings__nav-item"
                  aria-current={activeSection === item.id ? 'page' : undefined}
                  onClick={() => setActiveSection(item.id)}
                >
                  <Icon size={16} strokeWidth={1.8} />
                  {item.label}
                </button>
              )
            })}
          </nav>
        </aside>

        <main className="dsh-settings__content">
          <div className="dsh-settings__head">
            <h2 className="dsh-settings__title">
              {sectionTitle}
            </h2>
            <button
              type="button"
              className="dsh-conv__icon-btn"
              aria-label={text('关闭 Agent 设置', 'Close Agent settings')}
              onClick={onClose}
            >
              <X size={16} />
            </button>
          </div>

          <div className="dsh-settings__body">
        {activeSection === 'general' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('工作台偏好', 'Workspace preferences')}</div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('运行结束后保留状态胶囊', 'Keep status pill after a run')}</div>
              <div className="dsh-settings__row-desc">
                {text('关掉之后，标题栏只在运行进行中显示状态。', 'When off, the title bar only shows status while a run is active.')}
              </div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.keepRunPill}
                aria-label={text('运行结束后保留状态胶囊', 'Keep status pill after a run')}
                onClick={() =>
                  onChange({ ...settings, keepRunPill: !settings.keepRunPill })
                }
              />
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('栏宽', 'Panel widths')}</div>
              <div className="dsh-settings__row-desc">
                {text('把侧栏与详情栏恢复到默认宽度。', 'Restore the sidebar and details panel to their default widths.')}
              </div>
            </div>
            <div className="dsh-settings__control">
              <Button variant="outline" size="sm" onClick={onResetLayout}>
                {text('恢复默认', 'Restore defaults')}
              </Button>
            </div>
          </div>
        </section>}

        {activeSection === 'model' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('模型与推理', 'Model & reasoning')}</div>

          {configurationError && (
            <div className="dsh-settings__alert" role="alert">
              {configurationError}
            </div>
          )}

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('模型', 'Model')}</div>
              <div className="dsh-settings__row-desc">
                {runModel
                  ? language === 'en-US'
                    ? `The current run uses ${runModel}. Saved changes apply to the next run.`
                    : `当前运行使用 ${runModel}；保存的配置从下一次运行开始生效。`
                  : text('由服务端允许列表提供，保存后成为当前会话的持久配置。', 'Available models come from the service allowlist. Saved choices persist for this chat.')}
              </div>
            </div>
            <div className="dsh-settings__control">
              <SettingsSelect
                ariaLabel={text('Agent 模型', 'Agent model')}
                label={
                  selectedModel?.label
                   ?? (draft?.model
                     ? language === 'en-US' ? `${draft.model} (unavailable)` : `${draft.model}（当前不可用）`
                     : text('没有可用模型', 'No models available'))
                }
                selectedId={draft?.model ?? ''}
                sections={modelSections}
                disabled={controlsDisabled || availableModels.length === 0}
                onSelect={changeModel}
              />
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('默认推理档位', 'Default reasoning effort')}</div>
              <div className="dsh-settings__row-desc">
                {/* 整句写在一行：JSX 折行会在两段中文之间插进一个空格
                    （见 src/cjkJsxWhitespace.test.ts）。 */}
                <span>{text('选项来自当前模型声明的能力。切换到不兼容的模型时会恢复为模型默认。', 'Options are based on the selected model. Switching to an incompatible model restores its default.')}</span>{' '}
                <span>{text(`当前选择：${effortDescription}。`, `Current choice: ${effortDescription}.`)}</span>
              </div>
            </div>
            <div className="dsh-settings__control">
              <SettingsSelect
                ariaLabel={text('默认推理档位', 'Default reasoning effort')}
                label={agentEffortLabel(
                  draft?.reasoning_effort ?? '',
                  language,
                  effortLabels[draft?.reasoning_effort ?? ''],
                )}
                selectedId={draft?.reasoning_effort ?? ''}
                sections={effortSections}
                disabled={controlsDisabled || selectedModel === null}
                onSelect={(id) => {
                  if (!draft) return
                  setDraft({
                    ...draft,
                    reasoning_effort: id
                      ? id as AgentSessionConfigurationInput['reasoning_effort']
                      : null,
                  })
                }}
              />
            </div>
          </div>

          <div className="dsh-settings__actions">
            <span className="dsh-settings__save-state" role="status">
              {isConfigurationLoading
                ? text('正在读取服务端配置…', 'Loading configuration…')
                : isConfigurationSaving
                  ? text('正在保存…', 'Saving…')
                  : !canEditConfiguration
                    ? text('运行期间或权限不足时配置只读。', 'Configuration is read-only during a run or without permission.')
                    : dirty
                      ? text('有尚未保存的修改。', 'You have unsaved changes.')
                      : configurationPersisted
                        ? text('配置已与服务端同步。', 'Configuration is synced with the service.')
                        : text('本次新会话配置将在发送第一条消息时保存。', 'This new chat configuration will be saved with the first message.')}
            </span>
            <Button
              variant="ghost"
              size="sm"
              disabled={!dirty || isConfigurationSaving}
              onClick={resetConfiguration}
            >
              {text('撤销', 'Undo')}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={!dirty || controlsDisabled || draft === null}
              onClick={() => void saveConfiguration()}
            >
              {isConfigurationSaving ? text('保存中…', 'Saving…') : text('保存配置', 'Save configuration')}
            </Button>
          </div>
        </section>}

        {activeSection === 'notifications' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('跨设备运行通知', 'Cross-device run notifications')}</div>
          <div className="dsh-settings__alert dsh-settings__alert--info" role="status">
            {text('事件偏好和未读通知由服务端保存。启用离线推送后，关闭页面也能收到桌面提醒；未配置推送服务时会自动保留跨设备收件箱。', 'Event preferences and unread alerts are stored by the service. Offline push can notify you after the page closes; when push delivery is not configured, the cross-device inbox remains available.')}
          </div>
          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('桌面与离线推送', 'Desktop & offline push')}</div>
              <div className="dsh-settings__row-desc">
                {notificationPermission === 'unsupported'
                  ? text('当前浏览器不支持系统通知。', 'This browser does not support system notifications.')
                  : notificationPermission === 'denied'
                    ? text('通知已被浏览器阻止，请在站点权限中重新开启。', 'Notifications are blocked. Re-enable them in site permissions.')
                    : notificationPermission === 'granted'
                      ? settings.notifications.webPush
                        ? text('浏览器已授权，关闭页面后仍可接收。', 'Browser authorized; delivery continues after the page closes.')
                        : notificationCapabilities?.web_push_enabled
                          ? text('浏览器已授权；重新开启可注册离线推送。', 'Browser authorized; re-enable to register offline push.')
                          : text('浏览器已授权；服务端离线推送尚未配置。', 'Browser authorized; server-side offline push is not configured.')
                      : text('首次开启时会请求浏览器授权。', 'The browser will ask for permission when enabled.')}
              </div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.notifications.desktop}
                aria-label={text('桌面与离线推送', 'Desktop & offline push')}
                disabled={notificationPermission === 'unsupported' || notificationPermission === 'denied'}
                onClick={() => void toggleDesktopNotifications()}
              />
            </div>
          </div>
          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('邮件通知', 'Email notifications')}</div>
              <div className="dsh-settings__row-desc">
                {notificationCapabilities?.email_enabled
                  ? text('发送到当前登录账号的邮箱。', 'Send alerts to the email on the signed-in account.')
                  : text('管理员配置 SMTP 后可用。', 'Available after an administrator configures SMTP.')}
              </div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.notifications.email}
                aria-label={text('邮件通知', 'Email notifications')}
                disabled={!notificationCapabilities?.email_enabled}
                onClick={() => updateNotification('email', !settings.notifications.email)}
              />
            </div>
          </div>
          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('提示音', 'Notification sound')}</div>
              <div className="dsh-settings__row-desc">{text('状态需要注意时播放一声短提示音。', 'Play a short tone when a run needs attention.')}</div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.notifications.sound}
                aria-label={text('提示音', 'Notification sound')}
                onClick={() => {
                  const enabled = !settings.notifications.sound
                  updateNotification('sound', enabled)
                  if (enabled) playAgentNotificationTone()
                }}
              />
            </div>
          </div>
          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('标签页红点', 'Tab attention badge')}</div>
              <div className="dsh-settings__row-desc">{text('页面在后台时，在标题前显示红点提示。', 'Prefix the page title with a dot while the page is in the background.')}</div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.notifications.tabBadge}
                aria-label={text('标签页红点', 'Tab attention badge')}
                onClick={() => updateNotification('tabBadge', !settings.notifications.tabBadge)}
              />
            </div>
          </div>
          <div className="dsh-settings__section-title">{text('通知事件', 'Notification events')}</div>
          {([
            ['waitingInput', text('需要回答', 'Input required')],
            ['waitingApproval', text('等待审批', 'Approval required')],
            ['completed', text('运行完成', 'Run completed')],
            ['failed', text('运行失败或需要修复', 'Run failed or needs repair')],
          ] as const).map(([key, label]) => (
            <div className="dsh-settings__row" key={key}>
              <div className="dsh-settings__row-text">
                <div className="dsh-settings__row-title">{label}</div>
              </div>
              <div className="dsh-settings__control">
                <button
                  type="button"
                  className="dsh-settings__switch"
                  role="switch"
                  aria-checked={settings.notifications[key]}
                  aria-label={label}
                  onClick={() => updateNotification(key, !settings.notifications[key])}
                />
              </div>
            </div>
          ))}
          <div className="dsh-settings__actions">
            <span className="dsh-settings__save-state" role="status">{preferenceSyncLabel}</span>
            {preferenceSync.error && <Button variant="ghost" size="sm" onClick={onRefreshPreferences}>
              {text('重新读取', 'Reload')}
            </Button>}
          </div>
        </section>}

        {activeSection === 'runtime' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('运行环境', 'Runtime environment')}</div>
          <div className="dsh-settings__facts">
            <span className="dsh-settings__fact-key">{text('接受新任务', 'Accepting new tasks')}</span>
            <span className="dsh-settings__fact-val" data-tone={readinessTone}>
              {readinessError !== null
                ? language === 'en-US' ? `Read failed: ${readinessError}` : `读取失败：${readinessError}`
                : readiness === null
                  ? text('读取中…', 'Loading…')
                  : readiness.accepts_runs
                    ? text('是', 'Yes')
                    : language === 'en-US'
                      ? `No (missing ${readiness.missing_components.map((component) => runtimeComponentLabels[component]).join(' / ')})`
                      : `否（缺少 ${readiness.missing_components.map((component) => runtimeComponentLabels[component]).join(' / ')}）`}
            </span>
            <span className="dsh-settings__fact-key">{text('事件通道', 'Event channel')}</span>
            <span className="dsh-settings__fact-val">
              {agentStreamStatusLabel(streamStatus, language, getAgentStreamStatusLabel(streamStatus))}
            </span>
            <span className="dsh-settings__fact-key">{text('最近检测', 'Last checked')}</span>
            <span className="dsh-settings__fact-val">
              {readiness?.checked_at ?? readinessCheckedAt
                ? new Intl.DateTimeFormat(language, {
                    hour: '2-digit',
                    minute: '2-digit',
                    second: '2-digit',
                  }).format(new Date(readiness?.checked_at ?? readinessCheckedAt ?? ''))
                : text('尚未完成', 'Not completed yet')}
            </span>
            <span className="dsh-settings__fact-key">{text('后端版本', 'Backend version')}</span>
            <span className="dsh-settings__fact-val">{readiness?.backend_version ?? text('读取中…', 'Loading…')}</span>
            <span className="dsh-settings__fact-key">{text('运行节点', 'Runtime node')}</span>
            <span className="dsh-settings__fact-val">{readiness?.node ?? text('读取中…', 'Loading…')}</span>
            {(readiness?.components ?? runtimeComponents.map((component) => ({
              component,
              ready: false,
              checked_at: '',
              version: null,
              reason_code: null,
              detail: null,
            }))).map((componentStatus) => {
              const { component, ready } = componentStatus
              return (
                <Fragment key={component}>
                  <span className="dsh-settings__fact-key">{runtimeComponentLabels[component]}</span>
                  <span
                    className="dsh-settings__fact-val"
                    data-tone={readiness === null ? undefined : ready ? 'good' : 'bad'}
                  >
                    {readiness === null
                      ? text('未知', 'Unknown')
                      : ready
                        ? text('就绪', 'Ready')
                        : componentStatus.detail ?? text('未就绪', 'Not ready')}
                    {readiness !== null && componentStatus.version
                      ? ` · ${componentStatus.version}`
                      : ''}
                  </span>
                </Fragment>
              )
            })}
          </div>
          <div className="dsh-settings__actions">
            <span className="dsh-settings__save-state" role="status">
              {diagnosticsCopyState === 'copied'
                ? text('诊断信息已复制。', 'Diagnostics copied.')
                : diagnosticsCopyState === 'failed'
                  ? text('无法复制，请检查浏览器剪贴板权限。', 'Could not copy. Check clipboard permission.')
                  : text('诊断摘要不包含会话内容或个人数据。', 'The diagnostic summary contains no chat content or personal data.')}
            </span>
            <Button variant="outline" size="sm" onClick={onRefreshReadiness}>
              <RefreshCw size={14} aria-hidden="true" />
              {text('重新检测', 'Check again')}
            </Button>
            <Button variant="outline" size="sm" onClick={() => void copyDiagnostics()}>
              <Copy size={14} aria-hidden="true" />
              {text('复制诊断', 'Copy diagnostics')}
            </Button>
          </div>
        </section>}

        {activeSection === 'context' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('会话历史策略', 'Conversation history policy')}</div>
          <div className="dsh-settings__alert dsh-settings__alert--info" role="status">
            {text('这里的设置由服务端保存，并在 Agent 构建下一次运行上下文时真实执行。新会话始终不会继承旧会话内容。', 'These settings are stored and enforced by the service when it builds the next Agent run context. A new chat never inherits another chat.')}
          </div>
          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('引用当前会话历史', 'Use current chat history')}</div>
              <div className="dsh-settings__row-desc">{text('关闭后，下一次运行只使用本次输入，不再加载此前消息。', 'When disabled, the next run uses only the new input and does not load earlier messages.')}</div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.context.historyEnabled}
                aria-label={text('引用当前会话历史', 'Use current chat history')}
                onClick={() => onChange({
                  ...settings,
                  context: {
                    ...settings.context,
                    historyEnabled: !settings.context.historyEnabled,
                  },
                })}
              />
            </div>
          </div>
          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('历史引用期限', 'History reference window')}</div>
              <div className="dsh-settings__row-desc">{text('服务端只会把期限内的消息加入运行上下文，允许 1–365 天。', 'Only messages inside this 1–365 day window are added to run context.')}</div>
            </div>
            <div className="dsh-settings__control">
              <input
                className="dsh-settings__number"
                type="number"
                min={1}
                max={365}
                step={1}
                value={settings.context.historyRetentionDays}
                disabled={!settings.context.historyEnabled}
                aria-label={text('历史引用期限（天）', 'History reference window in days')}
                onChange={(event) => {
                  const value = Number(event.target.value)
                  if (!Number.isInteger(value) || value < 1 || value > 365) return
                  onChange({
                    ...settings,
                    context: { ...settings.context, historyRetentionDays: value },
                  })
                }}
              />
            </div>
          </div>
          <div className="dsh-settings__facts">
            <span className="dsh-settings__fact-key">{text('当前会话', 'Current chat')}</span>
            <span className="dsh-settings__fact-val">
              {settings.context.historyEnabled
                ? text(`引用最近 ${settings.context.historyRetentionDays} 天的历史`, `Uses history from the last ${settings.context.historyRetentionDays} days`)
                : text('不引用此前消息', 'Does not use earlier messages')}
            </span>
            <span className="dsh-settings__fact-key">{text('新建会话', 'New chat')}</span>
            <span className="dsh-settings__fact-val">{text('不会继承当前会话历史', 'Does not inherit history from the current chat')}</span>
            <span className="dsh-settings__fact-key">{text('上下文长度', 'Context length')}</span>
            <span className="dsh-settings__fact-val">{text('由服务端在安全预算内自动裁剪', 'Automatically bounded by the service')}</span>
          </div>
          <div className="dsh-settings__actions">
            <span className="dsh-settings__save-state">
              {preferenceSync.error
                ? preferenceSyncLabel
                : canStartFreshSession
                  ? text('设置已跨设备同步；也可以直接开始全新的无历史会话。', 'Settings are synced across devices; you can also start a completely fresh chat.')
                  : text('设置会自动同步；当前运行结束后才能新建会话。', 'Settings sync automatically; finish the current run before starting a new chat.')}
            </span>
            {preferenceSync.error && <Button variant="ghost" size="sm" onClick={onRefreshPreferences}>
              {text('重新读取', 'Reload')}
            </Button>}
            <Button
              variant="outline"
              size="sm"
              disabled={!canStartFreshSession}
              onClick={onStartFreshSession}
            >
              {text('开始无历史会话', 'Start history-free chat')}
            </Button>
          </div>
        </section>}
          </div>
        </main>
      </div>
    </div>
  )
}
