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
  AgentApprovalPolicy,
  AgentModelOption,
  AgentPermissionMode,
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
  effortDescriptions,
  effortLabels,
  fontSizeMax,
  fontSizeMin,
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

const permissionModeLabels: Record<AgentPermissionMode, string> = {
  ask_me: '逐步确认',
}

const approvalPolicyLabels: Record<AgentApprovalPolicy, string> = {
  always_ask: '始终询问',
}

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
  permissionModes: AgentPermissionMode[]
  approvalPolicies: AgentApprovalPolicy[]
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
  permissionModes,
  approvalPolicies,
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
            label: `${draft.model}（当前不可用）`,
            description: '服务端允许列表中已不存在该模型',
            disabled: true,
          }]
        : []
    return [{
      heading: '运行模型',
      items: [
        ...currentUnavailable,
        ...availableModels.map((option) => ({
          id: option.id,
          label: option.label,
          description: `支持 ${option.supported_reasoning_efforts.length} 个推理档位`,
        })),
      ],
    }]
  }, [availableModels, draft])
  const effortSections = useMemo<MenuSection[]>(() => [{
    heading: '推理档位',
    items: [
      {
        id: '',
        label: effortLabels[''],
        description: effortDescriptions[''],
      },
      ...supportedEfforts.map((effort) => ({
        id: effort,
        label: effortLabels[effort],
        description: effortDescriptions[effort],
      })),
    ],
  }], [supportedEfforts])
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
      ? effortDescriptions['']
      : effortDescriptions[draft.reasoning_effort]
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
        aria-label="关闭设置"
        onClick={onClose}
      />
      <div
        className="dsh-settings__panel"
        role="dialog"
        aria-modal="true"
        aria-label="Agent 工作台设置"
      >
        <aside className="dsh-settings__nav">
          <h1 className="dsh-settings__nav-title">设置</h1>
          <nav className="dsh-settings__nav-list" aria-label="设置分类">
            <button
              type="button"
              className="dsh-settings__nav-item"
              aria-current={activeSection === 'general' ? 'page' : undefined}
              onClick={() => setActiveSection('general')}
            >
              <Settings2 size={16} strokeWidth={1.8} />
              通用设置
            </button>
            <button
              type="button"
              className="dsh-settings__nav-item"
              aria-current={activeSection === 'model' ? 'page' : undefined}
              onClick={() => setActiveSection('model')}
            >
              <Bot size={16} strokeWidth={1.8} />
              模型
            </button>
            <button
              type="button"
              className="dsh-settings__nav-item"
              aria-current={activeSection === 'runtime' ? 'page' : undefined}
              onClick={() => setActiveSection('runtime')}
            >
              <Activity size={16} strokeWidth={1.8} />
              运行时
            </button>
          </nav>
        </aside>

        <main className="dsh-settings__content">
          <div className="dsh-settings__head">
            <h2 className="dsh-settings__title">
              {activeSection === 'general'
                ? '通用设置'
                : activeSection === 'model'
                  ? '模型'
                  : '运行时'}
            </h2>
            <button
              type="button"
              className="dsh-conv__icon-btn"
              aria-label="关闭设置"
              onClick={onClose}
            >
              <X size={16} />
            </button>
          </div>

          <div className="dsh-settings__body">
        {activeSection === 'general' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">外观</div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">主题</div>
              <div className="dsh-settings__row-desc">
                与全站共用一份偏好；「跟随系统」时由操作系统的深色设置决定。
              </div>
            </div>
            <div className="dsh-settings__control">
              <div className="dsh-settings__segmented" role="group" aria-label="主题">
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
                      {getThemeLabel(option.id)}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">正文字号</div>
              <div className="dsh-settings__row-desc">
                标题、工具行与时间戳按同一像素增量随动，层级不会被拉平。
              </div>
            </div>
            <div className="dsh-settings__control">
              <div className="dsh-settings__slider">
                <span
                  className="dsh-settings__slider-sample"
                  style={{ fontSize: fontSizeMin }}
                  aria-hidden="true"
                >
                  A
                </span>
                <input
                  type="range"
                  min={fontSizeMin}
                  max={fontSizeMax}
                  step={1}
                  value={settings.fontSize}
                  aria-label="正文字号"
                  onChange={(event) =>
                    onChange({
                      ...settings,
                      fontSize: Number(event.target.value),
                    })
                  }
                />
                <span
                  className="dsh-settings__slider-sample"
                  style={{ fontSize: fontSizeMax }}
                  aria-hidden="true"
                >
                  A
                </span>
              </div>
              <span className="dsh-settings__value">{settings.fontSize}px</span>
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">运行结束后保留状态胶囊</div>
              <div className="dsh-settings__row-desc">
                关掉之后，标题栏只在运行进行中显示状态。
              </div>
            </div>
            <div className="dsh-settings__control">
              <button
                type="button"
                className="dsh-settings__switch"
                role="switch"
                aria-checked={settings.keepRunPill}
                aria-label="运行结束后保留状态胶囊"
                onClick={() =>
                  onChange({ ...settings, keepRunPill: !settings.keepRunPill })
                }
              />
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">栏宽</div>
              <div className="dsh-settings__row-desc">
                把侧栏与详情栏恢复到默认宽度。
              </div>
            </div>
            <div className="dsh-settings__control">
              <Button variant="outline" size="sm" onClick={onResetLayout}>
                恢复默认
              </Button>
            </div>
          </div>
        </section>}

        {activeSection === 'model' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">模型</div>

          {configurationError && (
            <div className="dsh-settings__alert" role="alert">
              {configurationError}
            </div>
          )}

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">模型</div>
              <div className="dsh-settings__row-desc">
                {runModel
                  ? `当前运行使用 ${runModel}；保存的配置从下一次运行开始生效。`
                  : '由服务端允许列表提供，保存后成为当前会话的持久配置。'}
              </div>
            </div>
            <div className="dsh-settings__control">
              <SettingsSelect
                ariaLabel="Agent 模型"
                label={
                  selectedModel?.label
                  ?? (draft?.model ? `${draft.model}（当前不可用）` : '没有可用模型')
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
              <div className="dsh-settings__row-title">默认推理档位</div>
              <div className="dsh-settings__row-desc">
                {/* 整句写在一行：JSX 折行会在两段中文之间插进一个空格
                    （见 src/cjkJsxWhitespace.test.ts）。 */}
                <span>选项来自当前模型声明的能力。切换到不兼容的模型时会恢复为模型默认。</span>{' '}
                <span>当前选择：{effortDescription}。</span>
              </div>
            </div>
            <div className="dsh-settings__control">
              <SettingsSelect
                ariaLabel="默认推理档位"
                label={effortLabels[draft?.reasoning_effort ?? '']}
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

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">监管模式</div>
              <div className="dsh-settings__row-desc">
                服务端对当前工作区开放的权限模式；未开放的模式不会出现在列表中。
              </div>
            </div>
            <div className="dsh-settings__control">
              <select
                className="dsh-settings__value dsh-settings__select"
                value={draft?.permission_mode ?? ''}
                aria-label="监管模式"
                disabled={controlsDisabled || permissionModes.length < 2}
                onChange={(event) => {
                  if (!draft) return
                  setDraft({
                    ...draft,
                    permission_mode: event.target.value as AgentPermissionMode,
                  })
                }}
              >
                {permissionModes.map((mode) => (
                  <option key={mode} value={mode}>
                    {permissionModeLabels[mode] ?? mode}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">审批策略</div>
              <div className="dsh-settings__row-desc">
                决定高风险工具调用是否必须进入人工审批座位。
              </div>
            </div>
            <div className="dsh-settings__control">
              <select
                className="dsh-settings__value dsh-settings__select"
                value={draft?.approval_policy ?? ''}
                aria-label="审批策略"
                disabled={controlsDisabled || approvalPolicies.length < 2}
                onChange={(event) => {
                  if (!draft) return
                  setDraft({
                    ...draft,
                    approval_policy: event.target.value as AgentApprovalPolicy,
                  })
                }}
              >
                {approvalPolicies.map((policy) => (
                  <option key={policy} value={policy}>
                    {approvalPolicyLabels[policy] ?? policy}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="dsh-settings__actions">
            <span className="dsh-settings__save-state" role="status">
              {isConfigurationLoading
                ? '正在读取服务端配置…'
                : isConfigurationSaving
                  ? '正在保存…'
                  : !canEditConfiguration
                    ? '运行期间或权限不足时配置只读。'
                    : dirty
                      ? '有尚未保存的修改。'
                      : configurationPersisted
                        ? '配置已与服务端同步。'
                        : '本次新会话配置将在发送第一条消息时保存。'}
            </span>
            <Button
              variant="ghost"
              size="sm"
              disabled={!dirty || isConfigurationSaving}
              onClick={resetConfiguration}
            >
              撤销
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={!dirty || controlsDisabled || draft === null}
              onClick={() => void saveConfiguration()}
            >
              {isConfigurationSaving ? '保存中…' : '保存配置'}
            </Button>
          </div>
        </section>}

        {activeSection === 'runtime' && <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">运行时</div>
          <div className="dsh-settings__facts">
            <span className="dsh-settings__fact-key">接受新任务</span>
            <span className="dsh-settings__fact-val" data-tone={readinessTone}>
              {readinessError !== null
                ? `读取失败：${readinessError}`
                : readiness === null
                  ? '读取中…'
                  : readiness.accepts_runs
                    ? '是'
                    : `否（缺少 ${readiness.missing_components.join(' / ')}）`}
            </span>
            <span className="dsh-settings__fact-key">事件通道</span>
            <span className="dsh-settings__fact-val">
              {getAgentStreamStatusLabel(streamStatus)}
            </span>
          </div>
        </section>}
          </div>
        </main>
      </div>
    </div>
  )
}
