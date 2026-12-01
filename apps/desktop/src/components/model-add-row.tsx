import { useState } from 'react'

import type { AliceGateway } from '@/alice'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useI18n } from '@/i18n'
import { addProviderModel } from '@/lib/api/providers'
import { Loader2, Plus } from '@/lib/icons'
import { notify, notifyError } from '@/store/notifications'
import type { ModelOptionProvider } from '@/types/alice'

interface AddModelRowProps {
  /** Provider to declare the model on. */
  provider: Pick<ModelOptionProvider, 'name' | 'slug'>
  /** Live gateway when available; REST is used as the fallback. */
  gateway?: AliceGateway | null
  /** Called after a successful add so the caller can refetch the catalog. */
  onAdded?: () => Promise<unknown> | unknown
}

/**
 * Inline "declare a model id" form.
 *
 * A provider whose `/models` endpoint returns nothing (CCode's free plan is
 * app-only, some gateways expose a partial catalog) is still perfectly usable
 * once you name a model — this is the escape hatch that keeps it selectable
 * instead of letting the picker hide it.
 */
export function AddModelRow({ provider, gateway, onAdded }: AddModelRowProps) {
  const { t } = useI18n()
  const copy = t.modelVisibility
  const [model, setModel] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    const value = model.trim()

    if (!value || busy) {
      return
    }

    setBusy(true)

    try {
      if (gateway) {
        await gateway.request('model.add', { model: value, provider: provider.slug })
      } else {
        await addProviderModel(provider.slug, value)
      }

      setModel('')
      notify({ kind: 'success', message: copy.modelAdded(provider.name, value) })
      await onAdded?.()
    } catch (err) {
      notifyError(err, copy.addModelFailed)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      className="flex items-center gap-1.5 px-3 py-2"
      onSubmit={event => {
        event.preventDefault()
        void submit()
      }}
    >
      <Input
        aria-label={copy.addModelPlaceholder(provider.name)}
        className="h-7 flex-1 font-mono text-xs"
        onChange={event => setModel(event.target.value)}
        placeholder={copy.addModelPlaceholder(provider.name)}
        value={model}
      />
      <Button disabled={busy || !model.trim()} size="xs" type="submit" variant="secondary">
        {busy ? <Loader2 className="animate-spin" /> : <Plus />}
        {copy.addModelSubmit}
      </Button>
    </form>
  )
}
