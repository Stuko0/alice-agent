import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// Light stand-in for the real surface: the test only cares about DOM identity.
vi.mock('../browser', () => ({
  BrowserPane: () => <div data-testid="browser-pane" />
}))

import { $browserTabs, browserTabKey, clearBrowserTabs, upsertBrowserTab } from '@/store/browser-tabs'
import { I18nProvider } from '@/i18n'
import { $paneStates } from '@/store/panes'
import { $workbenchSessions, closeWorkbench, openWorkbenchTabKey } from '@/store/workbench'

import { WorkbenchPane } from '.'

function renderPane() {
  return render(
    <I18nProvider configClient={{ getConfig: async () => ({}), saveConfig: async () => ({ ok: true }) }}>
      <WorkbenchPane
        chatOpen
        cwd="/tmp"
        onActivateFile={() => undefined}
        onActivateFolder={() => undefined}
        overlayOpen={false}
        requestGateway={async <T,>() => ({}) as T}
      />
    </I18nProvider>
  )
}

describe('WorkbenchPane browser host', () => {
  beforeEach(() => {
    $paneStates.set({})
    $workbenchSessions.set({})
    clearBrowserTabs()
    closeWorkbench()
  })

  it('reuses one browser host when switching between browser tabs', () => {
    const first = upsertBrowserTab('https://example.dev/a')
    const second = upsertBrowserTab('https://example.dev/b')

    act(() => {
      openWorkbenchTabKey(browserTabKey(first))
      openWorkbenchTabKey(browserTabKey(second))
    })

    const rendered = renderPane()

    expect(rendered.container.querySelectorAll('[data-slot="browser-host"]')).toHaveLength(1)
    const surfaceBefore = rendered.getByTestId('browser-pane')

    act(() => {
      openWorkbenchTabKey(browserTabKey(first))
    })

    // Same DOM node ⇒ the surface was not unmounted/remounted by the switch.
    expect(rendered.container.querySelectorAll('[data-slot="browser-host"]')).toHaveLength(1)
    expect(rendered.getByTestId('browser-pane')).toBe(surfaceBefore)
    expect($browserTabs.get()).toHaveLength(2)
  })
})
