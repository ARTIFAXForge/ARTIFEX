import { Component, type ErrorInfo, type ReactNode } from 'react'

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
  state: AppErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): AppErrorBoundaryState {
    return { error }
  }

  componentDidUpdate(previous: AppErrorBoundaryProps): void {
    if (
      this.state.error !== null &&
      previous.resetKey !== this.props.resetKey
    ) {
      this.setState({ error: null })
    }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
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

  render(): ReactNode {
    const { error } = this.state
    if (!error) return this.props.children

    return (
      <div className="app-error-boundary" role="alert">
        <h1>这个界面加载失败了</h1>
        <p>
          页面渲染时发生异常，其余功能仍然可用。你可以重试当前视图，或重新加载整个应用。
        </p>
        <p className="app-error-boundary__detail">
          <code>{error.message || error.name || '未知渲染错误'}</code>
        </p>
        <div className="app-error-boundary__actions">
          <button type="button" onClick={this.handleRetry}>重试当前视图</button>
          <button type="button" onClick={this.handleReload}>重新加载应用</button>
        </div>
      </div>
    )
  }
}
