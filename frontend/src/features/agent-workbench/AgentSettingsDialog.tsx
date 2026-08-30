import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Bot,
  Check,
  Database,
  KeyRound,
  LockKeyhole,
  Monitor,
  Moon,
  Settings2,
  ShieldCheck,
  Sun,
  Wrench,
  X,
} from 'lucide-react'
import type {
  AgentApprovalPolicy,
  AgentModelOption,
  AgentPermissionMode,
  AgentRun,
  AgentRuntimeComponent,
  AgentRuntimeReadiness,
  AgentSessionConfigurationInput,
} from '../agent/types'

export type AgentSettingsDialogProps = {
  open: boolean
  workspaceId?: string
  canRunAgent: boolean
  readiness: AgentRuntimeReadiness | null
  run: AgentRun | null
  configuration: AgentSessionConfigurationInput | null
  availableModels: AgentModelOption[]
  permissionModes: AgentPermissionMode[]
  approvalPolicies: AgentApprovalPolicy[]
  isConfigurationLoading: boolean
  isConfigurationSaving: boolean
  configurationError: string | null
  canEditConfiguration: boolean
  onSaveConfiguration: (value: AgentSessionConfigurationInput) => Promise<boolean>
  onClose: () => void
}

type SettingsSection = 'general' | 'models' | 'tools' | 'presets'

const runtimeLabels: Record<AgentRuntimeComponent, string> = {
  agent_worker: 'Agent worker',
  postgres_checkpointer: 'Postgres Checkpointer',
  run_lease: 'Run 租约',
}

const settingsSections = [
  { id: 'general', label: '通用设置', icon: Settings2 },
  { id: 'models', label: '模型', icon: Database },
  { id: 'tools', label: '工具与权限', icon: Wrench },
  { id: 'presets', label: 'Agent 预设', icon: Bot },
] as const

const effortLabels = {
  off: '关闭',
  minimal: '极简',
  low: '低',
  medium: '中',
  high: '高',
  xhigh: '很高',
  max: '最高',
} as const

function SettingRow({
  title,
  description,
  children,
}: {
  title: string
  description?: string
  children: React.ReactNode
}) {
  return (
    <div className="aw-setting-row">
      <div className="aw-setting-row__copy">
        <strong>{title}</strong>
        {description && <span>{description}</span>}
      </div>
      <div className="aw-setting-row__control">{children}</div>
    </div>
  )
}

function StaticValue({ children }: { children: React.ReactNode }) {
  return (
    <span className="aw-static-select" title="由其他设置或服务端管理">
      {children}
      <LockKeyhole aria-hidden="true" />
    </span>
  )
}

function GeneralSettings({
  draft,
  canEdit,
  permissionModes,
  approvalPolicies,
  onChange,
}: {
  draft: AgentSessionConfigurationInput
  canEdit: boolean
  permissionModes: AgentPermissionMode[]
  approvalPolicies: AgentApprovalPolicy[]
  onChange: (value: AgentSessionConfigurationInput) => void
}) {
  return (
    <div className="aw-settings-section">
      <SettingRow
        title="当前 Agent 预设"
        description="新 Run 会继承当前 Session 的模型与监督配置。"
      >
        <StaticValue>标准模式</StaticValue>
      </SettingRow>
      <SettingRow title="权限模式" description="仅展示服务端明确开放的安全模式。">
        <select
          aria-label="权限模式"
          value={draft.permission_mode}
          disabled={!canEdit || permissionModes.length < 2}
          onChange={(event) => onChange({
            ...draft,
            permission_mode: event.target.value as AgentPermissionMode,
          })}
        >
          {permissionModes.map((mode) => (
            <option key={mode} value={mode}>
              {mode === 'ask_me' ? '逐步确认' : mode}
            </option>
          ))}
        </select>
      </SettingRow>
      <SettingRow title="审批策略" description="高风险工具操作如何进入人工确认。">
        <select
          aria-label="审批策略"
          value={draft.approval_policy}
          disabled={!canEdit || approvalPolicies.length < 2}
          onChange={(event) => onChange({
            ...draft,
            approval_policy: event.target.value as AgentApprovalPolicy,
          })}
        >
          {approvalPolicies.map((policy) => (
            <option key={policy} value={policy}>
              {policy === 'always_ask' ? '始终询问' : policy}
            </option>
          ))}
        </select>
      </SettingRow>
      <SettingRow title="界面语言">
        <StaticValue>跟随全局</StaticValue>
      </SettingRow>

      <div className="aw-setting-block">
        <strong>外观</strong>
        <div className="aw-appearance-options" role="group" aria-label="外观">
          <button type="button" disabled title="请使用全局主题开关切换外观">
            <Sun aria-hidden="true" />
            <span>浅色</span>
          </button>
          <button type="button" disabled title="请使用全局主题开关切换外观">
            <Moon aria-hidden="true" />
            <span>深色</span>
          </button>
          <button className="is-selected" type="button" disabled>
            <Monitor aria-hidden="true" />
            <span>跟随全局</span>
            <Check aria-hidden="true" />
          </button>
        </div>
      </div>

      <SettingRow
        title="运行中 Enter 键行为"
        description="终态后继续发送会创建同 Session 的下一轮 Run。"
      >
        <StaticValue>运行中锁定 · 结束后续聊</StaticValue>
      </SettingRow>
    </div>
  )
}

function ModelSettings({
  draft,
  run,
  availableModels,
  canEdit,
  onChange,
}: {
  draft: AgentSessionConfigurationInput
  run: AgentRun | null
  availableModels: AgentModelOption[]
  canEdit: boolean
  onChange: (value: AgentSessionConfigurationInput) => void
}) {
  const model = availableModels.find((item) => item.id === draft.model)
  const efforts = model?.supported_reasoning_efforts ?? []

  return (
    <div className="aw-settings-section aw-settings-section--cards">
      <div className="aw-settings-callout">
        <span className="aw-settings-callout__icon" aria-hidden="true"><KeyRound /></span>
        <div>
          <strong>凭据仍由后端托管，模型可以按会话切换</strong>
          <p>这里只保存服务端公开的模型 ID 与推理强度；浏览器不会读取或保存 API Key。</p>
        </div>
      </div>

      <SettingRow title="会话模型" description="保存后，下一轮 Run 使用该模型。">
        <select
          aria-label="会话模型"
          value={draft.model}
          disabled={!canEdit || availableModels.length === 0}
          onChange={(event) => {
            const next = availableModels.find((item) => item.id === event.target.value)
            const effort = draft.reasoning_effort
            onChange({
              ...draft,
              model: event.target.value,
              reasoning_effort:
                effort && next && !next.supported_reasoning_efforts.includes(effort)
                  ? null
                  : effort,
            })
          }}
        >
          {availableModels.map((option) => (
            <option key={option.id} value={option.id}>{option.label}</option>
          ))}
        </select>
      </SettingRow>

      <SettingRow title="推理强度" description="选项由当前模型能力决定。">
        <select
          aria-label="推理强度"
          value={draft.reasoning_effort ?? ''}
          disabled={!canEdit || efforts.length === 0}
          onChange={(event) => onChange({
            ...draft,
            reasoning_effort: event.target.value
              ? event.target.value as AgentSessionConfigurationInput['reasoning_effort']
              : null,
          })}
        >
          <option value="">模型默认</option>
          {efforts.map((effort) => (
            <option key={effort} value={effort}>{effortLabels[effort]}</option>
          ))}
        </select>
      </SettingRow>

      <div className="aw-settings-card">
        <div className="aw-settings-card__head">
          <div>
            <span className="aw-kicker">ACTIVE RUN</span>
            <strong>{run?.effective_model ?? draft.model}</strong>
          </div>
          <span className="aw-status-badge aw-status-badge--ok">{run ? '本轮已固化' : '会话默认'}</span>
        </div>
        <dl className="aw-settings-card__details">
          <div><dt>推理强度</dt><dd>{run?.effective_reasoning_effort ?? draft.reasoning_effort ?? '模型默认'}</dd></div>
          <div><dt>协议</dt><dd>OpenAI-compatible</dd></div>
          <div><dt>凭据</dt><dd>后端托管</dd></div>
        </dl>
      </div>
    </div>
  )
}

function ToolSettings({
  readiness,
  canRunAgent,
}: {
  readiness: AgentRuntimeReadiness | null
  canRunAgent: boolean
}) {
  const missing = new Set(readiness?.missing_components ?? [])
  const components = Object.entries(runtimeLabels) as Array<[AgentRuntimeComponent, string]>

  return (
    <div className="aw-settings-section aw-settings-section--cards">
      <div className="aw-settings-card">
        <div className="aw-settings-card__head">
          <div>
            <span className="aw-kicker">SUPERVISION</span>
            <strong>高风险操作需要人工审批</strong>
          </div>
          <ShieldCheck aria-hidden="true" />
        </div>
        <p>工具参数以安全摘要呈现；批准、驳回和补充信息都沿用服务端版本校验，避免对过期动作误操作。</p>
      </div>

      <div className="aw-settings-card">
        <div className="aw-settings-card__head">
          <div>
            <span className="aw-kicker">RUNTIME HEALTH</span>
            <strong>运行时组件</strong>
          </div>
          <span className={`aw-status-badge${readiness?.accepts_runs ? ' aw-status-badge--ok' : ''}`}>
            {readiness ? readiness.accepts_runs ? '可接受任务' : '未就绪' : '检查中'}
          </span>
        </div>
        <div className="aw-runtime-list">
          {components.map(([id, label]) => {
            const healthy = readiness ? !missing.has(id) : null
            return (
              <div key={id}>
                <span className={`aw-runtime-dot${healthy === true ? ' is-ok' : healthy === false ? ' is-missing' : ''}`} aria-hidden="true" />
                <span>{label}</span>
                <small>{healthy === null ? '读取中' : healthy ? '正常' : '缺失'}</small>
              </div>
            )
          })}
        </div>
      </div>

      <SettingRow title="当前角色" description="权限仍由后端 agent.run 守卫裁决。">
        <span className={`aw-status-badge${canRunAgent ? ' aw-status-badge--ok' : ''}`}>
          {canRunAgent ? '可运行 Agent' : '只读'}
        </span>
      </SettingRow>
    </div>
  )
}

function PresetSettings({ workspaceId }: { workspaceId?: string }) {
  return (
    <div className="aw-settings-section aw-settings-section--cards">
      <div className="aw-preset-card is-selected">
        <div className="aw-preset-card__icon" aria-hidden="true"><Bot /></div>
        <div className="aw-preset-card__copy">
          <div>
            <strong>岗位能力分析 Agent</strong>
            <span className="aw-status-badge aw-status-badge--ok">当前</span>
          </div>
          <p>面向岗位发现、技能图谱、简历画像、人岗匹配和学习路径的一体化任务预设。</p>
          <code>agent_chat@1 · {workspaceId ?? '当前工作区'}</code>
        </div>
      </div>
      <div className="aw-settings-callout aw-settings-callout--quiet">
        预设结构仍由服务端管理；模型、推理强度与监督策略已按 Session 持久化。
      </div>
    </div>
  )
}

type DialogContentProps = Omit<AgentSettingsDialogProps, 'open'>

function AgentSettingsDialogContent({
  workspaceId,
  canRunAgent,
  readiness,
  run,
  configuration,
  availableModels,
  permissionModes,
  approvalPolicies,
  isConfigurationLoading,
  isConfigurationSaving,
  configurationError,
  canEditConfiguration,
  onSaveConfiguration,
  onClose,
}: DialogContentProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const [section, setSection] = useState<SettingsSection>('general')
  const [draft, setDraft] = useState(configuration)
  const [didSave, setDidSave] = useState(false)
  const dirty = useMemo(() => (
    draft !== null
    && configuration !== null
    && JSON.stringify(draft) !== JSON.stringify(configuration)
  ), [configuration, draft])

  useEffect(() => {
    const dialog = dialogRef.current
    const previousFocus = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null
    if (!dialog) return

    if (typeof dialog.showModal === 'function') {
      if (!dialog.open) dialog.showModal()
    } else {
      // jsdom and older embedded WebViews do not implement showModal. The
      // semantic dialog still renders; production browsers take the modal path.
      dialog.setAttribute('open', '')
    }
    closeButtonRef.current?.focus()

    return () => {
      if (dialog.open && typeof dialog.close === 'function') dialog.close()
      previousFocus?.focus()
    }
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className="aw-settings-backdrop"
      aria-labelledby="aw-settings-title"
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <section className="aw-settings-dialog">
        <aside className="aw-settings-nav">
          <h2 id="aw-settings-title">Agent 运行配置</h2>
          <nav aria-label="设置分区">
            {settingsSections.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                className={section === id ? 'is-selected' : undefined}
                aria-current={section === id ? 'page' : undefined}
                onClick={() => setSection(id)}
              >
                <Icon aria-hidden="true" />
                <span>{label}</span>
              </button>
            ))}
          </nav>
        </aside>

        <div className="aw-settings-main">
          <header className="aw-settings-main__head">
            <div>
              <span className="aw-kicker">ARTIFEX AGENT</span>
              <strong>{settingsSections.find((item) => item.id === section)?.label}</strong>
            </div>
            <button
              ref={closeButtonRef}
              type="button"
              aria-label="关闭设置"
              onClick={onClose}
            >
              <X aria-hidden="true" />
            </button>
          </header>

          <div className="aw-settings-main__body">
            {configurationError && <div className="aw-notice aw-notice--error" role="alert">{configurationError}</div>}
            {!canEditConfiguration && run && (
              <div className="aw-settings-callout aw-settings-callout--quiet" role="status">
                当前 Run 已固化配置；任务结束后可修改下一轮使用的模型与推理强度。
              </div>
            )}
            {isConfigurationLoading || !draft ? (
              <div className="aw-settings-loading" role="status">
                {isConfigurationLoading ? '正在读取服务端配置…' : '没有可用的服务端配置。'}
              </div>
            ) : (
              <>
                {section === 'general' && (
                  <GeneralSettings
                    draft={draft}
                    canEdit={canEditConfiguration}
                    permissionModes={permissionModes}
                    approvalPolicies={approvalPolicies}
                    onChange={(value) => { setDraft(value); setDidSave(false) }}
                  />
                )}
                {section === 'models' && (
                  <ModelSettings
                    draft={draft}
                    run={run}
                    availableModels={availableModels}
                    canEdit={canEditConfiguration}
                    onChange={(value) => { setDraft(value); setDidSave(false) }}
                  />
                )}
                {section === 'tools' && <ToolSettings readiness={readiness} canRunAgent={canRunAgent} />}
                {section === 'presets' && <PresetSettings workspaceId={workspaceId} />}
              </>
            )}
          </div>

          <footer className="aw-settings-main__foot">
            <span role="status">{didSave ? '配置已保存，将从下一轮 Run 生效。' : dirty ? '有未保存的更改' : ''}</span>
            <button
              type="button"
              className="aw-btn"
              disabled={!dirty || isConfigurationSaving}
              onClick={() => setDraft(configuration)}
            >
              放弃更改
            </button>
            <button
              type="button"
              className="aw-btn aw-btn--primary"
              disabled={!dirty || !draft || !canEditConfiguration || isConfigurationSaving}
              onClick={() => {
                if (!draft) return
                void onSaveConfiguration(draft).then((saved) => {
                  if (saved) setDidSave(true)
                })
              }}
            >
              {isConfigurationSaving ? '保存中…' : '保存配置'}
            </button>
          </footer>
        </div>
      </section>
    </dialog>
  )
}

export function AgentSettingsDialog(props: AgentSettingsDialogProps) {
  const { open, onClose } = props
  useEffect(() => {
    if (!open) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [onClose, open])

  if (!open) return null
  return (
    <AgentSettingsDialogContent
      key={props.configuration ? 'configuration-ready' : 'configuration-loading'}
      {...props}
    />
  )
}
