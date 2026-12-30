import type { AgentCompactMode } from '@/store/session'
import { setCompactMode } from '@/store/session'

import type { GatewayRequester } from './yolo-session'

const BACKEND_VALUE: Record<AgentCompactMode, string> = {
  auto: 'auto',
  compact: 'on',
  full: 'off'
}

/**
 * Switch the agent's prompt/toolset mode via config.set.
 *
 * Intentionally deferred to the next session: the system prompt and toolset
 * must stay byte-stable for the life of a conversation (prompt caching).
 */
export async function setAgentCompactMode(
  requestGateway: GatewayRequester,
  mode: AgentCompactMode
): Promise<AgentCompactMode> {
  const result = await requestGateway<{ value?: string }>('config.set', {
    key: 'compact_mode',
    value: BACKEND_VALUE[mode]
  })

  const active = result?.value === 'compact' || result?.value === 'on'
    ? 'compact'
    : result?.value === 'full' || result?.value === 'off'
      ? 'full'
      : 'auto'

  setCompactMode(active)

  return active
}
