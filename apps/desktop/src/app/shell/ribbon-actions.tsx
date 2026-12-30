import { useStore } from '@nanostores/react'
import { useCallback, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useGatewayRequest } from '@/app/gateway/hooks/use-gateway-request'
import { CRON_ROUTE } from '@/app/routes'
import { useOverlayRouting } from '@/app/shell/hooks/use-overlay-routing'
import { Codicon } from '@/components/ui/codicon'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tip } from '@/components/ui/tooltip'
import { useI18n } from '@/i18n'
import { setAgentCompactMode } from '@/lib/compact-mode'
import { Check, Clock, Maximize, Settings2, Zap, ZapFilled, ZoomOut } from '@/lib/icons'
import { cn } from '@/lib/utils'
import { setGlobalYolo, setSessionYolo } from '@/lib/yolo-session'
import {
  $activeSessionId,
  $compactActive,
  $compactMode,
  $yoloActive,
  type AgentCompactMode,
  setYoloActive
} from '@/store/session'

const ACTION_BUTTON =
  'grid size-5 place-items-center rounded-[3px] text-(--ui-text-tertiary) transition-colors hover:bg-(--chrome-action-hover) hover:text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring/50'

/**
 * The handful of controls worth keeping in the reading view, styled to
 * disappear into the ribbon: Auto-approve, agents and cron.
 *
 * The old IDE-style statusbar carried far more (git review, terminal, browser
 * tabs, command center, version badges) — those now live in the titlebar / rail
 * / command palette, and repeating them here broke the Study shell's look.
 */
export function RibbonActions() {
  const { t } = useI18n()
  const copy = t.shell.statusbar
  const navigate = useNavigate()
  const { agentsOpen, cronOpen, openAgents } = useOverlayRouting()
  const yoloActive = useStore($yoloActive)
  const compactMode = useStore($compactMode)
  const compactActive = useStore($compactActive)
  const [modeOpen, setModeOpen] = useState(false)
  const { requestGateway } = useGatewayRequest()

  const modeIcons = {
    auto: Settings2,
    compact: ZoomOut,
    full: Maximize
  } as const

  const modeLabels: Record<AgentCompactMode, string> = {
    auto: copy.agentModeAutoLabel,
    compact: copy.agentModeCompactLabel,
    full: copy.agentModeFullLabel
  }

  const modeTips: Record<AgentCompactMode, string> = {
    auto: copy.agentModeAuto,
    compact: copy.agentModeCompact,
    full: copy.agentModeFull
  }

  const ModeIcon = modeIcons[compactMode]

  const chooseMode = useCallback(
    async (next: AgentCompactMode) => {
      setModeOpen(false)

      try {
        await setAgentCompactMode(requestGateway, next)
      } catch {
        // Keep the previous indicator on failure.
      }
    },
    [requestGateway]
  )

  const cycleMode = useCallback(
    (shiftKey: boolean) => {
      if (shiftKey) {
        const order: AgentCompactMode[] = ['auto', 'compact', 'full']
        const next = order[(order.indexOf(compactMode) + 1) % order.length]
        void chooseMode(next)

        return
      }

      setModeOpen(open => !open)
    },
    [chooseMode, compactMode]
  )

  // Same semantics as the TUI's Shift+Tab and the old statusbar: click toggles
  // this session (arming a fresh draft when there is no session yet), Shift+click
  // flips the persistent global approvals mode.
  const toggleYolo = useCallback(
    async (shiftKey: boolean) => {
      const next = !$yoloActive.get()

      setYoloActive(next)

      if (shiftKey) {
        try {
          await setGlobalYolo(requestGateway, next)
        } catch {
          setYoloActive(!next)
        }

        return
      }

      const sid = $activeSessionId.get()

      if (!sid) {
        return
      }

      try {
        await setSessionYolo(requestGateway, sid, next)
      } catch {
        setYoloActive(!next)
      }
    },
    [requestGateway]
  )

  return (
    <div className="flex items-center gap-0.5">
      <Popover onOpenChange={setModeOpen} open={modeOpen}>
        <Tip label={`${copy.agentMode}: ${modeLabels[compactMode]} — ${modeTips[compactMode]}`}>
          <PopoverTrigger asChild>
            <button
              aria-label={copy.agentMode}
              className={cn(
                ACTION_BUTTON,
                compactActive && 'text-(--theme-midground)',
                modeOpen && 'bg-(--chrome-action-hover) text-foreground'
              )}
              data-compact-mode={compactMode}
              data-ribbon-action="agent-mode"
              onClick={event => cycleMode(event.shiftKey)}
              type="button"
            >
              <ModeIcon className="size-3.5 opacity-80" />
            </button>
          </PopoverTrigger>
        </Tip>
        <PopoverContent align="end" className="w-60 p-1" sideOffset={6}>
          <div className="px-2 py-1 text-[0.7rem] text-muted-foreground">{copy.agentMode}</div>
          {(['auto', 'compact', 'full'] as AgentCompactMode[]).map(mode => {
            const Icon = modeIcons[mode]

            return (
              <Tip key={mode} label={modeTips[mode]}>
                <button
                  aria-pressed={compactMode === mode}
                  className={cn(
                    'flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs hover:bg-(--chrome-action-hover)',
                    compactMode === mode && 'text-foreground'
                  )}
                  data-agent-mode-option={mode}
                  onClick={() => void chooseMode(mode)}
                  type="button"
                >
                  <Icon className="size-3.5 shrink-0 opacity-80" />
                  <span className="min-w-0 flex-1 truncate">{modeLabels[mode]}</span>
                  {compactMode === mode && <Check className="size-3 shrink-0" />}
                </button>
              </Tip>
            )
          })}
        </PopoverContent>
      </Popover>
      <Tip label={yoloActive ? copy.yoloOn : copy.yoloOff}>
        <button
          aria-label="Auto-approve"
          aria-pressed={yoloActive}
          className={cn(ACTION_BUTTON, yoloActive && 'text-(--theme-midground)')}
          data-ribbon-action="hysteria"
          onClick={event => void toggleYolo(event.shiftKey)}
          type="button"
        >
          {yoloActive ? <ZapFilled className="size-3.5" /> : <Zap className="size-3.5 opacity-80" />}
        </button>
      </Tip>
      <Tip label={agentsOpen ? copy.closeAgents : copy.openAgents}>
        <button
          aria-label={copy.agents}
          aria-pressed={agentsOpen}
          className={cn(ACTION_BUTTON, agentsOpen && 'bg-(--chrome-action-hover) text-foreground')}
          data-ribbon-action="agents"
          onClick={openAgents}
          type="button"
        >
          <Codicon name="hubot" size="0.8rem" />
        </button>
      </Tip>
      <Tip label={copy.openCron}>
        <button
          aria-label={copy.cron}
          aria-pressed={cronOpen}
          className={cn(ACTION_BUTTON, cronOpen && 'bg-(--chrome-action-hover) text-foreground')}
          data-ribbon-action="cron"
          onClick={() => navigate(CRON_ROUTE)}
          type="button"
        >
          <Clock className="size-3.5 opacity-80" />
        </button>
      </Tip>
    </div>
  )
}
