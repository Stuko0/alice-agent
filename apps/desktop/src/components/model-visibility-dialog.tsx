import { useStore } from '@nanostores/react'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import type { AliceGateway } from '@/alice'
import { getGlobalModelOptions } from '@/alice'
import { useRefreshModelOptions } from '@/app/hooks/use-refresh-model-options'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { GlyphSpinner } from '@/components/ui/glyph-spinner'
import { Input } from '@/components/ui/input'
import { useI18n } from '@/i18n'
import { Loader2, Plus, RefreshCw, RotateCcw } from '@/lib/icons'
import { displayModelName, modelDisplayParts } from '@/lib/model-status-label'
import { cn } from '@/lib/utils'
import {
  $visibleModels,
  collapseModelFamilies,
  effectiveVisibleKeys,
  type ModelFamily,
  modelVisibilityKey,
  resetVisibleModels,
  setProviderVisibility,
  setVisibleModels,
  toggleModelVisibility
} from '@/store/model-visibility'
import type { ModelOptionProvider, ModelOptionsResponse } from '@/types/alice'

import { AddModelRow } from './model-add-row'

interface ModelVisibilityDialogProps {
  gw?: AliceGateway
  onOpenChange: (open: boolean) => void
  onOpenProviders: () => void
  open: boolean
  sessionId?: string | null
}

interface ProviderGroup {
  families: ModelFamily[]
  provider: ModelOptionProvider
  total: number
  visible: number
}

/**
 * Model visibility editor.
 *
 * Replaces the old 320px switch list: a wide two-pane dialog with a provider
 * rail (per-provider counts and All/None), a searchable model list, "hidden
 * only", reset-to-defaults and the inline "declare a model id" escape hatch
 * for providers whose `/models` endpoint advertises nothing.
 */
export function ModelVisibilityDialog({
  gw,
  onOpenChange,
  onOpenProviders,
  open,
  sessionId
}: ModelVisibilityDialogProps) {
  const { t } = useI18n()
  const copy = t.modelVisibility
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState('all')
  const [hiddenOnly, setHiddenOnly] = useState(false)
  const [addingFor, setAddingFor] = useState<string | null>(null)
  const stored = useStore($visibleModels)
  const { refresh, refreshing } = useRefreshModelOptions({ gateway: gw, sessionId })

  const modelOptions = useQuery({
    queryKey: ['model-options', sessionId || 'global'],
    queryFn: (): Promise<ModelOptionsResponse> => {
      if (gw && sessionId) {
        return gw.request<ModelOptionsResponse>('model.options', { session_id: sessionId })
      }

      return getGlobalModelOptions()
    },
    enabled: open
  })

  // A configured provider is always listed — including one whose catalog came
  // back empty. Hiding those was indistinguishable from a broken provider.
  const providers = useMemo(
    () => (modelOptions.data?.providers ?? []).filter(provider => provider.authenticated !== false),
    [modelOptions.data]
  )

  // One set for the whole render: computing it inside each row was O(rows ×
  // providers) on every toggle.
  const visibleKeys = useMemo(() => effectiveVisibleKeys(stored, providers), [stored, providers])

  const stats = useMemo(() => {
    const map = new Map<string, { total: number; visible: number }>()

    for (const provider of providers) {
      const families = collapseModelFamilies(provider.models ?? [])

      map.set(provider.slug, {
        total: families.length,
        visible: families.filter(family => visibleKeys.has(modelVisibilityKey(provider.slug, family.id))).length
      })
    }

    return map
  }, [visibleKeys, providers])

  const groups = useMemo<ProviderGroup[]>(() => {
    const q = search.trim().toLowerCase()

    return providers
      .filter(provider => selected === 'all' || provider.slug === selected)
      .map(provider => {
        const families = collapseModelFamilies(provider.models ?? [])
        const total = families.length

        const visibleCount = families.filter(family =>
          visibleKeys.has(modelVisibilityKey(provider.slug, family.id))
        ).length

        const shown = families.filter(family => {
          const key = modelVisibilityKey(provider.slug, family.id)

          if (hiddenOnly && visibleKeys.has(key)) {
            return false
          }

          if (!q) {
            return true
          }

          const { name, tag } = modelDisplayParts(family.id)

          return `${family.id} ${name} ${tag} ${displayModelName(family.id)} ${provider.name} ${provider.slug}`
            .toLowerCase()
            .includes(q)
        })

        return { families: shown, provider, total, visible: visibleCount }
      })
      .filter(group => group.families.length > 0 || (!search.trim() && !hiddenOnly))
  }, [hiddenOnly, providers, search, selected, visibleKeys])

  const toggle = (provider: ModelOptionProvider, family: ModelFamily) => {
    setVisibleModels(toggleModelVisibility($visibleModels.get(), providers, provider.slug, family.id))
  }

  const setWholeProvider = (provider: ModelOptionProvider, on: boolean) => {
    setVisibleModels(setProviderVisibility($visibleModels.get(), providers, provider.slug, on))
  }

  const reset = () => {
    resetVisibleModels()
    setHiddenOnly(false)
  }

  const loading = modelOptions.isPending && !modelOptions.data
  const selectedProvider = providers.find(provider => provider.slug === selected)
  const totalVisible = [...stats.values()].reduce((sum, entry) => sum + entry.visible, 0)
  const totalModels = [...stats.values()].reduce((sum, entry) => sum + entry.total, 0)

  return (
    <Dialog onOpenChange={onOpenChange} open={open}>
      <DialogContent className="flex h-[82vh] max-w-4xl flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="border-b px-4 py-3">
          <DialogTitle className="flex items-baseline gap-2 text-sm">
            {copy.title}
            <span className="font-mono text-[0.7rem] font-normal text-(--ui-text-tertiary)">
              {copy.visibleOfTotal(totalVisible, totalModels)}
            </span>
          </DialogTitle>
        </DialogHeader>

        <div className="flex items-center gap-2 border-b px-4 py-2">
          <Input
            className="h-8 flex-1 text-xs"
            onChange={event => setSearch(event.target.value)}
            placeholder={copy.search}
            value={search}
          />
          <Button
            aria-pressed={hiddenOnly}
            className={cn(hiddenOnly && 'border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary)')}
            onClick={() => setHiddenOnly(current => !current)}
            size="sm"
            type="button"
            variant="outline"
          >
            {copy.hiddenOnly}
          </Button>
          <Button onClick={reset} size="sm" type="button" variant="ghost">
            <RotateCcw />
            {copy.reset}
          </Button>
          <Button
            disabled={refreshing}
            onClick={() => void refresh()}
            size="sm"
            type="button"
            variant="ghost"
          >
            {refreshing ? <Loader2 className="animate-spin" /> : <RefreshCw />}
            {copy.refresh}
          </Button>
        </div>

        <div className="flex min-h-0 flex-1">
          <aside className="hidden w-52 shrink-0 flex-col overflow-y-auto border-r p-2 sm:flex">
            <button
              className={cn(
                'flex items-center justify-between rounded-md px-2 py-1.5 text-left text-xs transition',
                selected === 'all'
                  ? 'bg-(--ui-bg-tertiary) text-foreground'
                  : 'text-(--ui-text-secondary) hover:bg-(--chrome-action-hover)'
              )}
              onClick={() => setSelected('all')}
              type="button"
            >
              <span className="truncate">{copy.allProviders}</span>
            </button>
            {providers.map(provider => {
              const entry = stats.get(provider.slug) ?? { total: 0, visible: 0 }

              return (
                <button
                  className={cn(
                    'flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-xs transition',
                    selected === provider.slug
                      ? 'bg-(--ui-bg-tertiary) text-foreground'
                      : 'text-(--ui-text-secondary) hover:bg-(--chrome-action-hover)'
                  )}
                  key={provider.slug}
                  onClick={() => setSelected(provider.slug)}
                  type="button"
                >
                  <span className="min-w-0 truncate">{provider.name}</span>
                  <span
                    className={cn(
                      'shrink-0 font-mono text-[0.65rem] tabular-nums',
                      entry.visible === 0 ? 'text-amber-500' : 'text-(--ui-text-tertiary)'
                    )}
                  >
                    {entry.visible}/{entry.total}
                  </span>
                </button>
              )
            })}
          </aside>

          <div className="min-w-0 flex-1 overflow-y-auto">
            {loading ? (
              <div className="grid place-items-center py-14">
                <GlyphSpinner className="text-sm" />
              </div>
            ) : providers.length === 0 ? (
              <div className="px-4 py-12 text-center text-xs text-muted-foreground">
                {modelOptions.isPending ? <GlyphSpinner className="mx-auto text-sm" /> : copy.noAuthenticatedProviders}
              </div>
            ) : groups.length === 0 ? (
              <div className="px-4 py-12 text-center text-xs text-muted-foreground">{copy.noMatches}</div>
            ) : (
              groups.map(group => (
                <div key={group.provider.slug}>
                  <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-(--ui-stroke-quaternary) bg-card/95 px-3 py-1.5 backdrop-blur">
                    <span className="min-w-0 flex-1 truncate text-[0.7rem] font-medium uppercase tracking-wide text-(--ui-text-tertiary)">
                      {group.provider.name}
                    </span>
                    <span className="font-mono text-[0.65rem] text-(--ui-text-quaternary)">
                      {copy.visibleOfTotal(group.visible, group.total)}
                    </span>
                    <Button
                      onClick={() => setWholeProvider(group.provider, true)}
                      size="xs"
                      type="button"
                      variant="text"
                    >
                      {copy.showAll}
                    </Button>
                    <Button
                      onClick={() => setWholeProvider(group.provider, false)}
                      size="xs"
                      type="button"
                      variant="text"
                    >
                      {copy.showNone}
                    </Button>
                    <Button
                      aria-label={copy.addModel}
                      onClick={() => setAddingFor(current => (current === group.provider.slug ? null : group.provider.slug))}
                      size="icon-xs"
                      title={copy.addModel}
                      type="button"
                      variant="ghost"
                    >
                      <Plus />
                    </Button>
                  </div>

                  {group.total === 0 && (
                    <div className="px-3 py-2 text-xs text-muted-foreground">{copy.noModelsDiscovered}</div>
                  )}

                  {group.families.map(family => {
                    const { name, tag } = modelDisplayParts(family.id)
                    const key = modelVisibilityKey(group.provider.slug, family.id)

                    return (
                      <label
                        className="flex cursor-pointer items-center gap-2.5 px-3 py-1.5 text-xs hover:bg-accent/50"
                        key={key}
                      >
                        <Checkbox checked={visibleKeys.has(key)} onCheckedChange={() => toggle(group.provider, family)} />
                        <span className="min-w-0 flex-1 truncate">
                          {name}
                          {tag ? <span className="text-(--ui-text-tertiary)"> {tag}</span> : null}
                          {family.fastId ? (
                            <span className="ml-1 rounded-sm bg-(--ui-control-hover-background) px-1 text-[0.6rem] uppercase text-(--ui-text-tertiary)">
                              fast
                            </span>
                          ) : null}
                        </span>
                        {group.provider.pricing?.[family.id]?.free ? (
                          <span className="shrink-0 rounded-sm bg-emerald-500/15 px-1 text-[0.6rem] font-semibold uppercase text-emerald-600 dark:text-emerald-400">
                            {t.modelPicker.free}
                          </span>
                        ) : null}
                      </label>
                    )
                  })}

                  {addingFor === group.provider.slug && (
                    <AddModelRow
                      gateway={gw}
                      onAdded={() => {
                        setAddingFor(null)
                        void modelOptions.refetch()
                      }}
                      provider={group.provider}
                    />
                  )}
                </div>
              ))
            )}
          </div>
        </div>

        <div className="flex items-center justify-between border-t px-4 py-2">
          <Button
            className="text-(--ui-text-tertiary)"
            onClick={() => {
              onOpenChange(false)
              onOpenProviders()
            }}
            size="xs"
            type="button"
            variant="text"
          >
            {copy.addProvider}
          </Button>
          {selectedProvider ? (
            <span className="truncate px-2 font-mono text-[0.65rem] text-(--ui-text-quaternary)">
              {selectedProvider.slug}
            </span>
          ) : null}
          <Button onClick={() => onOpenChange(false)} size="sm" type="button" variant="outline">
            {copy.done}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
