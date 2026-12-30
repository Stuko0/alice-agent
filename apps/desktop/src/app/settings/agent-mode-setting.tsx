import { useStore } from '@nanostores/react'

import { useGatewayRequest } from '@/app/gateway/hooks/use-gateway-request'
import { Tip } from '@/components/ui/tooltip'
import { useI18n } from '@/i18n'
import { setAgentCompactMode } from '@/lib/compact-mode'
import { Check, Maximize, Settings2, ZoomOut } from '@/lib/icons'
import { cn } from '@/lib/utils'
import { $compactMode, type AgentCompactMode } from '@/store/session'

const MODES: AgentCompactMode[] = ['auto', 'compact', 'full']

/** Settings mirror of the session-view Agent mode button (deferred next session). */
export function AgentModeSetting() {
  const { t } = useI18n()
  const copy = t.shell.statusbar
  const mode = useStore($compactMode)
  const { requestGateway } = useGatewayRequest()
  const icons = { auto: Settings2, compact: ZoomOut, full: Maximize }

  const labels: Record<AgentCompactMode, string> = {
    auto: copy.agentModeAutoLabel,
    compact: copy.agentModeCompactLabel,
    full: copy.agentModeFullLabel
  }

  const tips: Record<AgentCompactMode, string> = {
    auto: copy.agentModeAuto,
    compact: copy.agentModeCompact,
    full: copy.agentModeFull
  }

  return (
    <div className="grid gap-2 rounded-lg border border-(--ui-stroke-tertiary) p-3" data-slot="agent-mode-setting">
      <div className="text-xs font-medium">{copy.agentMode}</div>
      <div className="flex flex-wrap gap-1">
        {MODES.map(item => {
          const Icon = icons[item]

          return (
            <Tip key={item} label={tips[item]}>
              <button
                aria-pressed={mode === item}
                className={cn(
                  'flex items-center gap-1.5 rounded px-2 py-1 text-xs hover:bg-(--chrome-action-hover)',
                  mode === item && 'bg-(--chrome-action-hover) text-foreground'
                )}
                data-agent-mode-option={item}
                onClick={() => void setAgentCompactMode(requestGateway, item)}
                type="button"
              >
                <Icon className="size-3.5" />
                {labels[item]}
                {mode === item && <Check className="size-3" />}
              </button>
            </Tip>
          )
        })}
      </div>
    </div>
  )
}
