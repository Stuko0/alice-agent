import { useStore } from '@nanostores/react'
import { useEffect } from 'react'

import { $workbenchStateRequest, workbenchStateSnapshot } from './workbench-governor'

/**
 * Answers the agent's `workbench(action='list')` request.
 *
 * The Workbench store lives in the renderer, so Python asks through the
 * blocking-prompt bridge and this always-mounted shell component replies with
 * the metadata snapshot (`workbench.state.respond`).
 */
export function WorkbenchStateResponder({
  requestGateway
}: {
  requestGateway: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>
}) {
  const requestId = useStore($workbenchStateRequest)

  useEffect(() => {
    if (!requestId) {
      return
    }

    $workbenchStateRequest.set(null)
    void requestGateway('workbench.state.respond', {
      request_id: requestId,
      state: JSON.stringify(workbenchStateSnapshot())
    }).catch(() => undefined)
  }, [requestGateway, requestId])

  return null
}
