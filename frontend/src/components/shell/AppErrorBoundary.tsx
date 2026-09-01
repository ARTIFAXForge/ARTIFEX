import { Component, type ErrorInfo, type ReactNode } from 'react'
import { readLanguagePreference } from '../../features/settings/settingsPreferences'

type AppErrorBoundaryProps = {
  children: ReactNode
  /** Remounts the subtree when this changes, so navigation clears a caught error. */
  resetKey?: string
  onError?: (error: Error, info: ErrorInfo) => void
}

type AppErrorBoundaryState = {
  error: Error | null
}

/**
 * Without this, any render-time throw blanks the whole workbench. The boundary
 * keeps the shell usable and offers the two recoveries that actually work:
 * remount the subtree, or reload the document.
 */
export class AppErrorBoundary extends Component<
  AppErrorBoundaryProps,
  AppErrorBoundaryState
> {
  override state: AppErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): AppErrorBoundaryState {
    return { error }
  }

  override componentDidUpdate(previous: AppErrorBoundaryProps): void {
    if (
      this.state.error !== null &&
      previous.resetKey !== this.props.resetKey
    ) {
      this.setState({ error: null })
    }
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    this.props.onError?.(error, info)
    // Kept as console output: there is no error-reporting endpoint yet, and
    // silently swallowing the stack would make these unreproducible.
    console.error('ARTIFEX 界面渲染失败', error, info.componentStack)
  }

  private handleRetry = (): void => {
    this.setState({ error: null })
  }

  private handleReload = (): void => {
    window.location.reload()
  }

  override render(): ReactNode {
    const { error } = this.state
    if (!error) return this.props.children

    const english = readLanguagePreference() === 'en-US'
    return (
      <div className="app-error-boundary" role="alert">
        <h1>{english ? 'This view failed to load' : '这个界面加载失败了'}</h1>
        <p>{english ? 'The current view cannot be displayed. Try again or reload the application.' : '当前界面暂时无法显示。请重试，或重新加载应用。'}</p>
        <div className="app-error-boundary__actions">
          <button type="button" onClick={this.handleRetry}>{english ? 'Retry view' : '重试当前视图'}</button>
          <button type="button" onClick={this.handleReload}>{english ? 'Reload application' : '重新加载应用'}</button>
        </div>
      </div>
    )
  }
}
