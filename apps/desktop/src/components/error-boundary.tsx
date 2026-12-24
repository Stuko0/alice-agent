import { Component, type ErrorInfo, type ReactNode, useState } from 'react'

import { Button } from '@/components/ui/button'
import { ErrorState } from '@/components/ui/error-state'
import { useI18n } from '@/i18n'

export interface ErrorBoundaryFallbackProps {
  error: Error
  reset: () => void
  /** React's component stack at the throw site, when the boundary caught it. */
  componentStack?: string
}

interface ErrorBoundaryProps {
  children: ReactNode
  fallback?: (props: ErrorBoundaryFallbackProps) => ReactNode
  label?: string
  onError?: (error: Error, info: ErrorInfo) => void
}

interface ErrorBoundaryState {
  error: Error | null
  componentStack: string
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null, componentStack: '' }

  static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    const tag = this.props.label ? `[error-boundary:${this.props.label}]` : '[error-boundary]'
    console.error(tag, error, info.componentStack)
    // Keep the stack in state: in a packaged build the renderer console is
    // gone, and the minified message alone ("React error #185") says nothing.
    this.setState({ componentStack: info.componentStack ?? '' })
    this.props.onError?.(error, info)
  }

  reset = () => {
    this.setState({ error: null, componentStack: '' })
  }

  render() {
    const { error, componentStack } = this.state

    if (!error) {
      return this.props.children
    }

    if (this.props.fallback) {
      return this.props.fallback({ error, reset: this.reset, componentStack })
    }

    return <RootErrorFallback componentStack={componentStack} error={error} reset={this.reset} />
  }
}

function RootErrorFallback({ error, reset, componentStack }: ErrorBoundaryFallbackProps) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)

  const details = [error.message, error.stack, componentStack].filter(Boolean).join('\n\n')

  const copyDetails = () => {
    void navigator.clipboard?.writeText(details).then(() => setCopied(true))
  }

  return (
    <div className="fixed inset-0 z-[1500] grid place-items-center bg-(--ui-chat-surface-background) p-6">
      <ErrorState
        className="w-full max-w-[28rem]"
        description={error.message || t.errors.boundaryDesc}
        title={t.errors.boundaryTitle}
      >
        <Button className="font-semibold" onClick={reset} size="lg">
          {t.common.retry}
        </Button>
        <Button onClick={() => window.location.reload()} variant="text">
          {t.errors.reloadWindow}
        </Button>
        <Button onClick={() => void window.aliceDesktop?.revealLogs()?.catch(() => undefined)} variant="text">
          {t.errors.openLogs}
        </Button>
        {details ? (
          <details className="mt-2 w-full text-left text-xs text-muted-foreground">
            <summary className="cursor-pointer select-none">{t.errors.boundaryDetails}</summary>
            {componentStack ? (
              <div className="mt-2">
                <div className="font-semibold">{t.errors.boundaryComponentStack}</div>
                <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-all rounded bg-(--ui-bg-tertiary)/60 p-2">
                  {componentStack}
                </pre>
              </div>
            ) : null}
            <Button className="mt-2" onClick={copyDetails} size="sm" variant="text">
              {copied ? t.errors.boundaryCopied : t.errors.boundaryCopy}
            </Button>
          </details>
        ) : null}
      </ErrorState>
    </div>
  )
}
