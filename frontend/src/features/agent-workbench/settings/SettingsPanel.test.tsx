import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { SettingsPanel, type SettingsPanelProps } from './SettingsPanel'
import { defaultWorkbenchSettings } from './workbenchSettings'
import { getBrowserNotificationPermission, playAgentNotificationTone } from '../notifications'
import { disableAgentPushNotifications, enableAgentPushNotifications, supportsAgentPushNotifications } from '../pushNotifications'

vi.mock('../notifications', () => ({ getBrowserNotificationPermission: vi.fn(() => 'granted'), playAgentNotificationTone: vi.fn() }))
vi.mock('../pushNotifications', () => ({ disableAgentPushNotifications: vi.fn(), enableAgentPushNotifications: vi.fn(), supportsAgentPushNotifications: vi.fn() }))

function setup(overrides: Partial<SettingsPanelProps> = {}) {
  const props: SettingsPanelProps = {
    settings: structuredClone(defaultWorkbenchSettings), onChange: vi.fn(),
    readiness: null, readinessError: null, readinessCheckedAt: null,
    streamStatus: 'idle', run: null,
    configuration: { model: 'model-a', reasoning_effort: 'high', permission_mode: 'ask_me', approval_policy: 'always_ask' },
    availableModels: [
      { id: 'model-a', label: 'Model A', supported_reasoning_efforts: ['low', 'high'] },
      { id: 'model-b', label: 'Model B', supported_reasoning_efforts: ['low'] },
    ],
    preferenceSync: { loaded: true, saving: false, error: null, updatedAt: null },
    onRefreshPreferences: vi.fn(), isConfigurationLoading: false, isConfigurationSaving: false,
    configurationError: null, configurationPersisted: true, canEditConfiguration: true,
    onSaveConfiguration: vi.fn().mockResolvedValue(true), onRefreshReadiness: vi.fn(),
    onRequestNotificationPermission: vi.fn().mockResolvedValue(true),
    notificationCapabilities: { web_push_enabled: true, web_push_public_key: 'test-public-key', email_enabled: true },
    canStartFreshSession: true, onStartFreshSession: vi.fn(), onResetLayout: vi.fn(), onClose: vi.fn(),
    ...overrides,
  }
  return { ...render(<SettingsPanel {...props} />), props }
}
const open = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

beforeEach(() => {
  userEvent.setup()
  window.localStorage.setItem('artifex:language', 'en-US')
  vi.mocked(getBrowserNotificationPermission).mockReturnValue('granted')
  vi.mocked(supportsAgentPushNotifications).mockReturnValue(true)
  vi.mocked(enableAgentPushNotifications).mockResolvedValue(true)
})

describe('Agent settings interaction contracts', () => {
  it('enters on the active section and keeps Tab focus inside the modal', () => {
    setup()
    const dialog = screen.getByRole('dialog', { name: 'Agent settings' })
    const buttons = within(dialog).getAllByRole('button')

    expect(screen.getByRole('button', { name: 'Workspace' })).toHaveFocus()
    buttons.at(-1)?.focus()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(buttons[0]).toHaveFocus()
  })

  it('restores panel widths, updates status preference, and offers a keyboard exit', () => {
    const { props } = setup()
    fireEvent.click(screen.getByRole('switch', { name: 'Keep status pill after a run' }))
    expect(props.onChange).toHaveBeenCalledWith(expect.objectContaining({ keepRunPill: false }))
    open('Restore defaults')
    expect(props.onResetLayout).toHaveBeenCalledOnce()
    fireEvent.keyDown(document, { key: 'a' })
    expect(props.onClose).not.toHaveBeenCalled()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(props.onClose).toHaveBeenCalledOnce()
  })

  it('normalizes incompatible model effort, saves, and resets rejected edits', async () => {
    const { props } = setup({ onSaveConfiguration: vi.fn().mockResolvedValue(false) })
    open('Model & reasoning')
    open('Agent model')
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Model B/ }))
    expect(screen.getByRole('button', { name: 'Agent model' })).toHaveFocus()
    open('Save configuration')
    await waitFor(() => expect(props.onSaveConfiguration).toHaveBeenCalledWith({ ...props.configuration, model: 'model-b', reasoning_effort: null }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Agent model' })).toHaveTextContent('Model A'))
    open('Default reasoning effort')
    fireEvent.click(screen.getByRole('menuitemradio', { name: /^Low/ }))
    open('Undo')
    expect(screen.getByRole('button', { name: 'Save configuration' })).toBeDisabled()
    open('Default reasoning effort')
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it.each([
    [{ isConfigurationLoading: true }, 'Loading configuration…'],
    [{ isConfigurationSaving: true }, 'Saving…'],
    [{ canEditConfiguration: false }, 'Configuration is read-only during a run or without permission.'],
    [{ configurationPersisted: false }, 'This new chat configuration will be saved with the first message.'],
  ] as const)('communicates configuration state %j', (overrides, expected) => {
    setup(overrides)
    open('Model & reasoning')
    expect(screen.getByRole('status')).toHaveTextContent(expected)
    if (!('configurationPersisted' in overrides)) expect(screen.getByRole('button', { name: 'Agent model' })).toBeDisabled()
  })

  it('explains missing models, resets invalid efforts, and handles absent configuration', () => {
    const { props, rerender } = setup({ configuration: { model: 'removed', reasoning_effort: 'high', permission_mode: 'ask_me', approval_policy: 'always_ask' }, configurationError: 'Model unavailable' })
    open('Model & reasoning')
    expect(screen.getByRole('alert')).toHaveTextContent('Model unavailable')
    open('Agent model')
    expect(screen.getByRole('menuitemradio', { name: /removed/ })).toBeDisabled()
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Model A/ }))
    expect(screen.getByRole('button', { name: 'Default reasoning effort' })).toHaveTextContent('High')
    rerender(<SettingsPanel {...props} configuration={{ ...props.configuration!, model: 'model-b' }} />)
    expect(screen.getByRole('button', { name: 'Default reasoning effort' })).not.toHaveTextContent('High')
    rerender(<SettingsPanel {...props} configuration={null} availableModels={[]} />)
    expect(screen.getByRole('button', { name: 'Agent model' })).toHaveTextContent('No models available')
    expect(screen.getByRole('button', { name: 'Agent model' })).toBeDisabled()
  })

  it.each([
    { granted: false, supported: true, push: true },
    { granted: true, supported: false, push: true },
    { granted: true, supported: true, push: false },
    { granted: true, supported: true, push: true },
  ])('registers offline push only when permission and capabilities allow it: %j', async ({ granted, supported, push }) => {
    vi.mocked(supportsAgentPushNotifications).mockReturnValue(supported)
    const { props } = setup({
      onRequestNotificationPermission: vi.fn().mockResolvedValue(granted),
      notificationCapabilities: { web_push_enabled: push, web_push_public_key: 'test-public-key', email_enabled: false },
    })
    open('Run notifications')
    fireEvent.click(screen.getByRole('switch', { name: 'Desktop & offline push' }))
    await waitFor(() => expect(props.onRequestNotificationPermission).toHaveBeenCalledOnce())
    if (!granted) {
      expect(props.onChange).not.toHaveBeenCalled()
    } else {
      await waitFor(() => expect(props.onChange).toHaveBeenCalledWith(expect.objectContaining({ notifications: expect.objectContaining({ desktop: true, webPush: supported && push }) })))
    }
    expect(enableAgentPushNotifications).toHaveBeenCalledTimes(granted && supported && push ? 1 : 0)
    expect(screen.getByRole('switch', { name: 'Email notifications' })).toBeDisabled()
  })

  it.each(['unsupported', 'denied', 'default'] as const)('reflects browser notification permission: %s', (permission) => {
    vi.mocked(getBrowserNotificationPermission).mockReturnValue(permission)
    setup()
    open('Run notifications')
    const toggle = screen.getByRole('switch', { name: 'Desktop & offline push' })
    if (permission === 'default') expect(toggle).toBeEnabled()
    else expect(toggle).toBeDisabled()
  })

  it('disables push, toggles independent event preferences, and plays sound only when enabling', () => {
    const settings = structuredClone(defaultWorkbenchSettings)
    settings.notifications.desktop = true
    settings.notifications.webPush = true
    const { props, rerender } = setup({ settings })
    open('Run notifications')
    fireEvent.click(screen.getByRole('switch', { name: 'Desktop & offline push' }))
    expect(disableAgentPushNotifications).toHaveBeenCalledOnce()
    expect(props.onChange).toHaveBeenCalledWith(expect.objectContaining({ notifications: expect.objectContaining({ desktop: false, webPush: false }) }))
    for (const name of ['Email notifications', 'Notification sound', 'Tab attention badge', 'Input required', 'Approval required', 'Run completed', 'Run failed or needs repair']) {
      fireEvent.click(screen.getByRole('switch', { name }))
    }
    expect(playAgentNotificationTone).toHaveBeenCalledOnce()
    rerender(<SettingsPanel {...props} settings={{ ...settings, notifications: { ...settings.notifications, sound: true } }} />)
    fireEvent.click(screen.getByRole('switch', { name: 'Notification sound' }))
    expect(playAgentNotificationTone).toHaveBeenCalledOnce()
  })

  it.each([
    [{ loaded: false, saving: false, error: null, updatedAt: null }, 'Loading service settings…'],
    [{ loaded: true, saving: true, error: null, updatedAt: null }, 'Syncing to all devices…'],
    [{ loaded: true, saving: false, error: null, updatedAt: '2026-09-02' }, 'Synced across devices.'],
    [{ loaded: true, saving: false, error: 'Offline', updatedAt: null }, 'Sync failed: Offline'],
  ])('reports preference synchronization %j', (preferenceSync, message) => {
    const { props } = setup({ preferenceSync })
    open('Run notifications')
    expect(screen.getByText(message)).toBeInTheDocument()
    if (preferenceSync.error) {
      open('Reload')
      expect(props.onRefreshPreferences).toHaveBeenCalledOnce()
    }
  })

  it('validates history bounds, disables history input, and starts a fresh session', () => {
    const { props, rerender } = setup()
    open('Context & memory')
    const input = screen.getByRole('spinbutton')
    for (const value of ['0', '366', '1.5']) fireEvent.change(input, { target: { value } })
    expect(props.onChange).not.toHaveBeenCalled()
    fireEvent.change(input, { target: { value: '30' } })
    expect(props.onChange).toHaveBeenLastCalledWith(expect.objectContaining({ context: { historyEnabled: true, historyRetentionDays: 30 } }))
    fireEvent.click(screen.getByRole('switch', { name: 'Use current chat history' }))
    expect(props.onChange).toHaveBeenLastCalledWith(expect.objectContaining({ context: { historyEnabled: false, historyRetentionDays: 90 } }))
    open('Start history-free chat')
    expect(props.onStartFreshSession).toHaveBeenCalledOnce()
    rerender(<SettingsPanel {...props} canStartFreshSession={false} settings={{ ...props.settings, context: { historyEnabled: false, historyRetentionDays: 90 } }} />)
    expect(screen.getByRole('spinbutton')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Start history-free chat' })).toBeDisabled()
    expect(screen.getByText('Does not use earlier messages')).toBeInTheDocument()
  })

  it('copies unknown runtime diagnostics and reports clipboard failures without chat data', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.spyOn(navigator, 'clipboard', 'get').mockReturnValue({ writeText } as unknown as Clipboard)
    const { props } = setup({ readinessError: 'Offline', readinessCheckedAt: '2026-09-02T00:00:00Z' })
    open('Runtime environment')
    expect(screen.getByText('Read failed: Offline')).toBeInTheDocument()
    open('Check again')
    expect(props.onRefreshReadiness).toHaveBeenCalledOnce()
    open('Copy diagnostics')
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Diagnostics copied.'))
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining('agent_worker: unknown'))
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining('readiness_error: Offline'))
    writeText.mockRejectedValueOnce(new Error('Permission denied'))
    open('Copy diagnostics')
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Could not copy.'))
  })

  it.each(['zh-CN', 'en-US'])('reports missing runtime components and successful recovery in %s', async (language) => {
    window.localStorage.setItem('artifex:language', language)
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.spyOn(navigator, 'clipboard', 'get').mockReturnValue({ writeText } as unknown as Clipboard)
    const { props, rerender } = setup({ readiness: {
      accepts_runs: false, missing_components: ['agent_worker'], checked_at: '2026-09-02T00:00:00Z', backend_version: 'test-version', node: 'test-node',
      components: [
        { component: 'agent_worker', ready: false, checked_at: '', version: null, reason_code: null, detail: null },
        { component: 'run_lease', ready: false, checked_at: '', version: 'v1', reason_code: 'lease_missing', detail: 'Lease unavailable' },
        { component: 'postgres_checkpointer', ready: true, checked_at: '', version: 'v1', reason_code: null, detail: null },
      ],
    } })
    open(language === 'en-US' ? 'Runtime environment' : '运行环境')
    expect(screen.getByText('Lease unavailable · v1')).toBeInTheDocument()
    open(language === 'en-US' ? 'Copy diagnostics' : '复制诊断')
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(expect.stringContaining('version=unknown, reason=none, detail=none')))
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining('run_lease: not_ready, version=v1, reason=lease_missing, detail=Lease unavailable'))
    rerender(<SettingsPanel {...props} readiness={{ ...props.readiness!, accepts_runs: true, missing_components: [] }} />)
    expect(screen.getByText(language === 'en-US' ? 'Yes' : '是')).toBeInTheDocument()
  })
})
