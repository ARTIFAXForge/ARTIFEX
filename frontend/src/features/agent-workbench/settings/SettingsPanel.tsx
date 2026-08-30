import { useEffect } from 'react'
import type { KeyboardEvent } from 'react'
import { Monitor, Moon, Sun, X } from 'lucide-react'
import {
  applyThemePreference,
  getThemeLabel,
  writeStoredTheme,
  type ThemePreference,
} from '../../../components/shell/theme'
import type {
  AgentRuntimeReadiness,
  AgentStreamStatus,
} from '../../agent/types'
import { getAgentStreamStatusLabel } from '../../agent/agentLogic'
import { Button } from '../ui/atoms'
import {
  effortDescriptions,
  effortLabels,
  fontSizeMax,
  fontSizeMin,
  reasoningEffortOptions,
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

export type SettingsPanelProps = {
  settings: WorkbenchSettings
  onChange: (settings: WorkbenchSettings) => void
  theme: ThemePreference
  onThemeChange: (preference: ThemePreference) => void
  readiness: AgentRuntimeReadiness | null
  readinessError: string | null
  streamStatus: AgentStreamStatus
  onResetLayout: () => void
  onClose: () => void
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
export function SettingsPanel({
  settings,
  onChange,
  theme,
  onThemeChange,
  readiness,
  readinessError,
  streamStatus,
  onResetLayout,
  onClose,
}: SettingsPanelProps) {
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

  return (
    <div
      className="dsh-settings"
      role="dialog"
      aria-modal="true"
      aria-label="Agent 工作台设置"
      onKeyDown={(event: KeyboardEvent<HTMLDivElement>) => {
        if (event.key === 'Escape') onClose()
      }}
    >
      <div className="dsh-settings__head">
        <h1 className="dsh-settings__title">设置</h1>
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
        <section className="dsh-settings__section">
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
        </section>

        <section className="dsh-settings__section">
          <div className="dsh-settings__section-title">模型</div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">默认推理档位</div>
              <div className="dsh-settings__row-desc">
                {/* 整句写在一行：JSX 折行会在两段中文之间插进一个空格
                    （见 src/cjkJsxWhitespace.test.ts）。 */}
                <span>新建运行时带上的档位。显式档位必须由模型原生支持，服务端不会自动降档。</span>{' '}
                <span>当前选择：{effortDescriptions[settings.defaultEffort]}。</span>
              </div>
            </div>
            <div className="dsh-settings__control">
              <select
                className="dsh-settings__value"
                style={{ minWidth: 140, textAlign: 'left' }}
                value={settings.defaultEffort}
                aria-label="默认推理档位"
                onChange={(event) =>
                  onChange({
                    ...settings,
                    defaultEffort: event.target
                      .value as WorkbenchSettings['defaultEffort'],
                  })
                }
              >
                {reasoningEffortOptions.map((effort) => (
                  <option key={effort || 'default'} value={effort}>
                    {effortLabels[effort]}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="dsh-settings__row">
            <div className="dsh-settings__row-text">
              <div className="dsh-settings__row-title">监管模式</div>
              <div className="dsh-settings__row-desc">
                <span>当前后端只接受「逐步确认」（ask_me）：R2 及以上的工具调用必须由人裁决。</span>{' '}
                <span>另外两种模式在契约里存在，但创建接口尚未开放。</span>
              </div>
            </div>
            <div className="dsh-settings__control">
              <span className="dsh-settings__value" style={{ minWidth: 96 }}>
                逐步确认
              </span>
            </div>
          </div>
        </section>

        <section className="dsh-settings__section">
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
        </section>
      </div>
    </div>
  )
}
