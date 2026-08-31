import { useId } from 'react'
import { Check, Globe2, Languages, X } from 'lucide-react'

import type { LanguagePreference } from './settingsPreferences'
import './LanguageDialog.css'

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

export type LanguageDialogProps = {
  value: LanguagePreference
  onChange: (value: LanguagePreference) => void
  onClose: () => void
}

/**
 * 语言是侧栏 EN 按钮的一键目标，也是设置页里的一行；两处共用这一个弹窗，
 * 免得同一个偏好长出两套选项。
 */
export function LanguageDialog({
  value,
  onChange,
  onClose,
}: LanguageDialogProps) {
  const titleId = useId()
  const english = value === 'en-US'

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
            <p>{english ? 'Interface language' : '界面语言'}</p>
            <h2 id={titleId}>{english ? 'Choose a language' : '选择语言'}</h2>
          </div>
          <button
            className="settings-language-dialog__close"
            type="button"
            aria-label={english ? 'Close language picker' : '关闭语言选择'}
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
          {english
            ? 'Your language choice is saved in this browser.'
            : '语言偏好会保存在当前浏览器中。'}
        </p>
      </article>
    </div>
  )
}
