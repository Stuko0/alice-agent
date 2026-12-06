import { useStore } from '@nanostores/react'

import { ContextUsagePanel } from '@/app/shell/context-usage-panel'
import { Button } from '@/components/ui/button'
import { Codicon } from '@/components/ui/codicon'
import { useI18n } from '@/i18n'
import { exportSession } from '@/lib/session-export'
import { $activeSessionId, $connection, $currentUsage } from '@/store/session'

interface ContextPaneProps {
  requestGateway: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>
}

/**
 * The Context tab: the same breakdown the statusbar popover shows, with room
 * to grow (session stats, export) without crowding the statusbar.
 */
export function ContextPane({ requestGateway }: ContextPaneProps) {
  const { t } = useI18n()
  const sessionId = useStore($activeSessionId)
  const usage = useStore($currentUsage)
  const connection = useStore($connection)

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-(--ui-sidebar-surface-background) text-(--ui-text-tertiary)">
      <div className="flex h-8 shrink-0 items-center gap-2 border-b border-(--ui-stroke-tertiary) px-2.5">
        <Codicon name="pulse" size="0.8125rem" />
        <span className="font-display text-[0.72rem] uppercase tracking-[0.16em] text-foreground">
          {t.workbench.context}
        </span>
        <span className="flex-1" />
        <Button
          aria-label={t.common.save}
          disabled={!sessionId}
          onClick={() => sessionId && void exportSession(sessionId, { profile: connection?.profile })}
          size="icon-xs"
          variant="ghost"
        >
          <Codicon name="download" size="0.8125rem" />
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        <ContextUsagePanel currentUsage={usage} requestGateway={requestGateway} sessionId={sessionId} />
      </div>
    </div>
  )
}
