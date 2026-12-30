import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { I18nProvider } from '@/i18n'
import { setCompactMode } from '@/store/session'

const requestGateway = vi.fn()

vi.mock('@/app/gateway/hooks/use-gateway-request', () => ({
  useGatewayRequest: () => ({ requestGateway })
}))
vi.mock('@/app/shell/hooks/use-overlay-routing', () => ({
  useOverlayRouting: () => ({ agentsOpen: false, cronOpen: false, openAgents: vi.fn() })
}))
vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn()
}))
vi.mock('@/components/ui/tooltip', () => ({
  Tip: ({ children, label }: { children: React.ReactNode; label: string }) => (
    <span data-tip={label}>{children}</span>
  )
}))

import { AgentModeSetting } from '../settings/agent-mode-setting'

import { RibbonActions } from './ribbon-actions'

afterEach(() => {
  cleanup()
  requestGateway.mockReset()
  setCompactMode('auto')
})

describe('Agent mode controls', () => {
  it('renders the session-view button with an icon and tooltip for the active mode', () => {
    render(
      <I18nProvider configClient={null} initialLocale="en">
        <RibbonActions />
      </I18nProvider>
    )

    const btn = screen.getByRole('button', { name: 'Agent mode' })
    expect(btn.dataset.ribbonAction).toBe('agent-mode')
    expect(btn.dataset.compactMode).toBe('auto')
    expect(btn.closest('[data-tip]')?.getAttribute('data-tip')).toContain('Auto — compact prompt')
    expect(btn.querySelector('svg')).not.toBeNull()
  })

  it('cycles modes on Shift+click with a deferred config.set', async () => {
    requestGateway.mockResolvedValue({ value: 'compact' })
    render(
      <I18nProvider configClient={null} initialLocale="en">
        <RibbonActions />
      </I18nProvider>
    )

    const btn = screen.getByRole('button', { name: 'Agent mode' })
    fireEvent.click(btn, { shiftKey: true })
    await waitFor(() => expect(requestGateway).toHaveBeenCalledWith('config.set', {
      key: 'compact_mode', value: 'on'
    }))
    await waitFor(() => expect(btn.dataset.compactMode).toBe('compact'))
  })

  it('offers all three modes with distinct icons and tooltips in Settings', () => {
    render(
      <I18nProvider configClient={null} initialLocale="en">
        <AgentModeSetting />
      </I18nProvider>
    )

    const options = ['auto', 'compact', 'full'].map(mode =>
      document.querySelector(`[data-agent-mode-option="${mode}"]`)
    )

    expect(options.every(Boolean)).toBe(true)
    const tips = options.map(el => el?.closest('[data-tip]')?.getAttribute('data-tip'))
    expect(new Set(tips).size).toBe(3)
    expect(tips[1]).toContain('Compact — reduced prompt')
    expect(tips[2]).toContain('Full — full prompt')
    expect(options.every(el => el?.querySelector('svg'))).toBe(true)
  })

  it('persists the chosen mode via config.set', async () => {
    requestGateway.mockResolvedValue({ value: 'off' })
    render(
      <I18nProvider configClient={null} initialLocale="en">
        <AgentModeSetting />
      </I18nProvider>
    )

    fireEvent.click(document.querySelector('[data-agent-mode-option="full"]')!)
    await waitFor(() => expect(requestGateway).toHaveBeenCalledWith('config.set', {
      key: 'compact_mode', value: 'off'
    }))
  })
})
