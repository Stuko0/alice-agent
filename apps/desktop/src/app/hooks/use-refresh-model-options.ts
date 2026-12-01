import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'

import type { AliceGateway } from '@/alice'
import { getGlobalModelOptions } from '@/alice'
import { useI18n } from '@/i18n'
import { notify, notifyError } from '@/store/notifications'
import type { ModelOptionsResponse } from '@/types/alice'

interface UseRefreshModelOptionsArgs {
  gateway?: AliceGateway | null
  sessionId?: string | null
}

interface UseRefreshModelOptionsResult {
  refresh: () => Promise<void>
  refreshing: boolean
}

/**
 * Force a live model-catalog refresh and tell the user what happened.
 *
 * The backend caches built-in catalogs on disk for an hour and custom
 * providers' `/models` probe in-process for the same, so a plain refetch is
 * not a refresh — `refresh: true` is what busts both caches. Every surface
 * shares the `['model-options', …]` prefix; the scoped key is updated in
 * place and the rest are marked stale without a redundant network round-trip.
 */
export function useRefreshModelOptions({
  gateway,
  sessionId
}: UseRefreshModelOptionsArgs): UseRefreshModelOptionsResult {
  const { t } = useI18n()
  const copy = t.shell.modelMenu
  const queryClient = useQueryClient()
  const [refreshing, setRefreshing] = useState(false)

  const refresh = useCallback(async () => {
    if (refreshing) {
      return
    }

    setRefreshing(true)

    try {
      const next =
        gateway && sessionId
          ? await gateway.request<ModelOptionsResponse>('model.options', {
              refresh: true,
              session_id: sessionId
            })
          : await getGlobalModelOptions({ refresh: true })

      queryClient.setQueryData<ModelOptionsResponse>(['model-options', sessionId || 'global'], next)
      void queryClient.invalidateQueries({ queryKey: ['model-options'], refetchType: 'none' })

      const providers = next.providers ?? []
      const withModels = providers.filter(provider => (provider.models?.length ?? 0) > 0).length

      const empty = providers.filter(
        provider => provider.is_user_defined && (provider.models?.length ?? 0) === 0
      ).length

      if (empty > 0) {
        notify({ kind: 'warning', message: copy.refreshedSome(withModels, empty) })
      } else {
        notify({ kind: 'success', message: copy.refreshed(withModels) })
      }
    } catch (err) {
      notifyError(err, copy.refreshFailed)
    } finally {
      setRefreshing(false)
    }
  }, [copy, gateway, queryClient, refreshing, sessionId])

  return { refresh, refreshing }
}
