import { useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import {
  Activity,
  Bot,
  ChevronDown,
  Monitor,
  Moon,
  Settings2,
  Sun,
  X,
} from 'lucide-react'
import {
  applyThemePreference,
  getThemeLabel,
  writeStoredTheme,
  type ThemePreference,
} from '../../../components/shell/theme'
import type {
  AgentModelOption,
  AgentRun,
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
  effortDescriptions,
  effortLabels,
  type WorkbenchSettings,
} from './workbenchSettings'
import './settings.css'

const themeOptions: readonly {
  id: ThemePreference
  icon: typeof Sun
}[] = [
  { id: 'system', icon: Monitor },
  { id: 'light', icon: Sun },
  { id: 'dark', icon: Moon },
]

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
  theme: ThemePreference
  onThemeChange: (preference: ThemePreference) => void
  readiness: AgentRuntimeReadiness | null
  readinessError: string | null
  streamStatus: AgentStreamStatus
  run: AgentRun | null
  configuration: AgentSessionConfigurationInput | null
  availableModels: AgentModelOption[]
  isConfigurationLoading: boolean
  isConfigurationSaving: boolean
  configurationError: string | null
  configurationPersisted: boolean
  canEditConfiguration: boolean
  onSaveConfiguration: (
    configuration: AgentSessionConfigurationInput,
  ) => Promise<boolean>
  onResetLayout: () => void
  onClose: () => void
}

type SettingsSection = 'general' | 'model' | 'runtime'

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
 * 主题走全站那一份偏好（components/shell/theme.ts）：在这里改主题和在顶栏里改
 * 应该是同一件事，各存一份必然会打架。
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
  theme,
  onThemeChange,
  readiness,
  readinessError,
  streamStatus,
  run,
  configuration,
  availableModels,
  isConfigurationLoading,
  isConfigurationSaving,
  configurationError,
  configurationPersisted,
  canEditConfiguration,
  onSaveConfiguration,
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

  // Escape 关闭：这是接管型面板的通用逃生口。
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent): void => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  function pickTheme(preference: ThemePreference): void {
    writeStoredTheme(preference)
    applyThemePreference(preference)
    onThemeChange(preference)
  }

  const readinessTone =
    readiness === null ? undefined : readiness.accepts_runs ? 'good' : 'bad'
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
        aria-label={text('关闭设置', 'Close settings')}
        onClick={onClose}
      />
      <div
        className="dsh-settings__panel"
        role="dialog"
        aria-modal="true"
        aria-label={text('Agent 工作台设置', 'Agent workbench settings')}
      >
        <aside className="dsh-settings__nav">
          <h1 className="dsh-settings__nav-title">{text('设置', 'Settings')}</h1>
          <nav className="dsh-settings__nav-list" aria-label={text('设置分类', 'Settings categories')}>
            <button
              type="button"
              className="dsh-settings__nav-item"
              aria-current={activeSection === 'general' ? 'page' : undefined}
              onClick={() => setActiveSection('general')}
            >
              <Settings2 size={16} strokeWidth={1.8} />
              {text('通用设置', 'General')}
            </button>
            <button
              type="button"
              className="dsh-settings__nav-item"
              aria-current={activeSection === 'model' ? 'page' : undefined}
              onClick={() => setActiveSection('model')}
            >
              <Bot size={16} strokeWidth={1.8} />
              {text('模型', 'Model')}
            </button>
            <button
              type="button"
              className="dsh-settings__nav-item"
              aria-current={activeSection === 'runtime' ? 'page' : undefined}
              onClick={() => setActiveSection('runtime')}
            >
              <Activity size={16} strokeWidth={1.8} />
              {text('运行时', 'Runtime')}
            </button>
          </nav>
        </aside>

        <main className="dsh-settings__content">
          <div className="dsh-settings__head">
            <h2 className="dsh-settings__title">
              {activeSection === 'general'
                ? text('通用设置', 'General')
                : activeSection === 'model'
                  ? text('模型', 'Model')
                  : text('运行时', 'Runtime')}
            </h2>
            <button
              type="button"
              className="dsh-conv__icon-btn"
              aria-label={text('关闭设置', 'Close settings')}
              onClick={onClose}
            >
              <X size={16} />
            </button>
          </div>

          <div className="dsh-settings__body">
        {activeSection === 'general' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('外观', 'Appearance')}</div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">{text('主题', 'Theme')}</div>
              <div className="dsh-settings__row-desc">
                {text('与全站共用一份偏好；「跟随系统」时由操作系统的深色设置决定。', 'Shared with the rest of ARTIFEX. System mode follows your operating system appearance.')}
              </div>
            </div>
            <div className="dsh-settings__control">
              <div className="dsh-settings__segmented" role="group" aria-label={text('主题', 'Theme')}>
                {themeOptions.map((option) => {
                  const Icon = option.icon
                  return (
                    <button
                      key={option.id}
                      type="button"
                      className="dsh-settings__segment"
                      aria-pressed={theme === option.id}
                      onClick={() => pickTheme(option.id)}
                    >
                      <Icon size={14} strokeWidth={1.8} aria-hidden="true" />
                      {language === 'en-US'
                        ? ({ system: 'System', light: 'Light', dark: 'Dark' } as const)[option.id]
                        : getThemeLabel(option.id)}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>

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
          <div className="dsh-settings__section-title">{text('模型', 'Model')}</div>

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

        {activeSection === 'runtime' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">{text('运行时', 'Runtime')}</div>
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
                      ? `No (missing ${readiness.missing_components.join(' / ')})`
                      : `否（缺少 ${readiness.missing_components.join(' / ')}）`}
            </span>
            <span className="dsh-settings__fact-key">{text('事件通道', 'Event channel')}</span>
            <span className="dsh-settings__fact-val">
              {agentStreamStatusLabel(streamStatus, language, getAgentStreamStatusLabel(streamStatus))}
            </span>
          </div>
        </section>}
          </div>
        </main>
      </div>
    </div>
  )
}
