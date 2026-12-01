import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ModelOptionsResponse } from '@/types/alice'

import { ModelVisibilityDialog } from './model-visibility-dialog'

const getGlobalModelOptions = vi.fn()
const addProviderModel = vi.fn()

vi.mock('@/alice', () => ({
  getGlobalModelOptions: () => getGlobalModelOptions()
}))

vi.mock('@/lib/api/providers', () => ({
  addProviderModel: (provider: string, model: string) => addProviderModel(provider, model)
}))

vi.mock('@/store/notifications', () => ({
  notify: vi.fn(),
  notifyError: vi.fn()
}))

const RESPONSE: ModelOptionsResponse = {
  model: 'glm-5.4',
  provider: 'ccode',
  providers: [
    {
      authenticated: true,
      is_user_defined: true,
      models: ['glm-5.4', 'glm-5.3'],
      name: 'CCode',
      slug: 'ccode'
    },
    {
      authenticated: true,
      is_user_defined: true,
      models: [],
      name: 'Empty Co',
      slug: 'empty'
    },
    {
      authenticated: false,
      models: [],
      name: 'OpenAI',
      slug: 'openai'
    }
  ]
}

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  return render(
    <QueryClientProvider client={client}>
      <ModelVisibilityDialog
        onOpenChange={() => {}}
        onOpenProviders={() => {}}
        open
      />
    </QueryClientProvider>
  )
}

describe('ModelVisibilityDialog', () => {
  beforeEach(() => {
    cleanup()
    window.localStorage.clear()
    getGlobalModelOptions.mockResolvedValue(RESPONSE)
    addProviderModel.mockResolvedValue({ added: true, model: 'glm-5.4', ok: true, provider: 'empty' })
  })

  it('lists configured providers, including one with no models', async () => {
    renderDialog()

    // Rail + headers: CCode and Empty Co are configured; the unauthenticated
    // OpenAI row must stay out of the editor.
    expect((await screen.findAllByText('CCode')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Empty Co').length).toBeGreaterThan(0)
    expect(screen.queryByText('OpenAI')).toBeNull()
    expect(screen.getByText('The endpoint returned no models. Declare an id to use it.')).toBeTruthy()
  })

  it('hides and restores a whole provider', async () => {
    renderDialog()
    await screen.findAllByText('CCode')

    const first = () => screen.getAllByRole('checkbox')[0]
    expect(first().getAttribute('data-state')).toBe('checked')

    fireEvent.click(screen.getAllByRole('button', { name: 'None' })[0])
    expect(first().getAttribute('data-state')).toBe('unchecked')

    fireEvent.click(screen.getAllByRole('button', { name: 'All' })[0])
    expect(first().getAttribute('data-state')).toBe('checked')
  })

  it('declares a model id for a provider with an empty catalog', async () => {
    renderDialog()
    await screen.findAllByText('Empty Co')

    // The per-provider "+" opens the inline form.
    fireEvent.click(screen.getAllByRole('button', { name: 'Add model' })[1])
    const input = screen.getByPlaceholderText('Model id for Empty Co')
    fireEvent.change(input, { target: { value: 'my-model' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Add' }).at(-1)!)

    await waitFor(() => expect(addProviderModel).toHaveBeenCalledWith('empty', 'my-model'))
  })
})
