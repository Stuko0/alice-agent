import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AliceGateway } from '@/alice'

import { MobileSettings } from './mobile-settings'

vi.mock('@/store/notifications', () => ({
  notify: vi.fn(),
  notifyError: vi.fn()
}))

const DEVICE = {
  created_at: 1_700_000_000,
  has_pubkey: false,
  id: 'dev_abc',
  last_seen: 1_700_100_000,
  name: 'Pixel 9',
  scopes: ['read', 'prompt']
}

const PAIRING = {
  code: 'JQ23CVR587',
  expires_at: Math.floor(Date.now() / 1000) + 300,
  host: '192.168.0.14',
  label: 'Alice Mobile',
  link: 'alice://pair?v=1&host=192.168.0.14&port=9119&code=JQ23CVR587',
  port: 9119,
  profile: '',
  qr: 'data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=',
  reachable: false,
  reason: 'loopback' as const,
  suggest_port: 9119,
  tls: false,
  warning: 'The dashboard is bound to loopback.'
}

const ENTRY = {
  action: 'prompt',
  detail: { chars: 12, preview: 'resume the build' },
  device_id: DEVICE.id,
  device_name: DEVICE.name,
  method: 'prompt.submit',
  peer: '10.0.0.5',
  session_id: 'live-1',
  stored_session_id: 'stored-9',
  ts: 1_700_200_000
}

function fakeGateway(overrides: Partial<Record<string, unknown>> = {}) {
  const responses: Record<string, unknown> = {
    'devices.audit': {
      entries: [ENTRY],
      stats: { by_action: { prompt: 1 }, by_device: { 'Pixel 9': 1 }, total: 1 }
    },
    'devices.list': { devices: [DEVICE] },
    'devices.revoke': { device_id: DEVICE.id, revoked: true },
    'pair.create': PAIRING,
    ...overrides
  }

  const request = vi.fn(async (method: string) => responses[method])

  return { request } as unknown as AliceGateway & { request: ReturnType<typeof vi.fn> }
}

describe('MobileSettings', () => {
  beforeEach(() => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
  })

  it('explains that pairing needs a gateway', () => {
    render(<MobileSettings gateway={null} />)

    expect(screen.getByText('Mobile pairing unavailable')).toBeTruthy()
  })

  it('lists paired devices from the backend', async () => {
    const gateway = fakeGateway()

    render(<MobileSettings gateway={gateway} />)

    expect(await screen.findAllByText('Pixel 9')).not.toHaveLength(0)
    expect(screen.getByText('dev_abc')).toBeTruthy()
    expect(gateway.request).toHaveBeenCalledWith('devices.list')
    expect(gateway.request).toHaveBeenCalledWith('devices.audit', { device_id: undefined, limit: 100 })
  })

  it('renders the audit feed and opens the linked session', async () => {
    const onOpenSession = vi.fn()
    const gateway = fakeGateway()

    render(<MobileSettings gateway={gateway} onOpenSession={onOpenSession} />)

    expect(await screen.findByText('Prompt')).toBeTruthy()
    expect(screen.getByText('“resume the build”')).toBeTruthy()
    expect(screen.getByText('1 action(s)')).toBeTruthy()

    fireEvent.click(screen.getByText('Open session'))
    expect(onOpenSession).toHaveBeenCalledWith('stored-9')
  })

  it('keeps a dead QR hidden and shows the command that fixes it', async () => {
    const gateway = fakeGateway()

    render(<MobileSettings gateway={gateway} />)
    await screen.findAllByText('Pixel 9')

    fireEvent.click(screen.getByText('Generate code'))

    await waitFor(() => expect(screen.getByText('JQ23C-VR587')).toBeTruthy())
    expect(screen.getByText('This computer is only reachable from itself')).toBeTruthy()
    expect(
      screen.getByText('alice serve --host 0.0.0.0 --port 9119')
    ).toBeTruthy()
    expect(gateway.request).toHaveBeenCalledWith('pair.create', { ttl: 300 })

    // No QR until the user explicitly asks: nothing listens on that address.
    expect(screen.queryByAltText('Open Alice Mobile → Connect and scan this code.')).toBeNull()

    fireEvent.click(screen.getByText('Show the QR anyway'))
    expect(screen.getByAltText('Open Alice Mobile → Connect and scan this code.')).toBeTruthy()
  })

  it('shows the QR directly when the target is reachable', async () => {
    const gateway = fakeGateway({
      'pair.create': { ...PAIRING, reachable: true, reason: '' }
    })

    render(<MobileSettings gateway={gateway} />)
    await screen.findAllByText('Pixel 9')
    fireEvent.click(screen.getByText('Generate code'))

    await waitFor(() =>
      expect(screen.getByAltText('Open Alice Mobile → Connect and scan this code.')).toBeTruthy()
    )
    expect(screen.queryByText('This computer is only reachable from itself')).toBeNull()
  })

  it('shows the no-dashboard warning and falls back when QR is unavailable', async () => {
    const gateway = fakeGateway({
      'pair.create': { ...PAIRING, qr: '', reachable: false, reason: 'no_dashboard', suggest_port: 9119 }
    })

    render(<MobileSettings gateway={gateway} />)
    await screen.findAllByText('Pixel 9')

    fireEvent.click(screen.getByText('Generate code'))

    await waitFor(() => expect(screen.getByText('No running dashboard detected')).toBeTruthy())

    fireEvent.click(screen.getByText('Show the QR anyway'))
    expect(screen.getByText(/QR rendering is unavailable/)).toBeTruthy()
  })

  it('revokes a device after confirmation and refreshes', async () => {
    const gateway = fakeGateway()

    render(<MobileSettings gateway={gateway} />)
    await screen.findAllByText('Pixel 9')

    fireEvent.click(screen.getByText('Revoke'))

    await waitFor(() => expect(gateway.request).toHaveBeenCalledWith('devices.revoke', { device_id: 'dev_abc' }))
    expect(window.confirm).toHaveBeenCalled()
    await waitFor(() => expect(gateway.request.mock.calls.filter(c => c[0] === 'devices.list').length).toBe(2))
  })

  it('does not revoke when the confirmation is dismissed', async () => {
    vi.mocked(window.confirm).mockReturnValue(false)
    const gateway = fakeGateway()

    render(<MobileSettings gateway={gateway} />)
    await screen.findAllByText('Pixel 9')

    fireEvent.click(screen.getByText('Revoke'))

    expect(gateway.request).not.toHaveBeenCalledWith('devices.revoke', expect.anything())
  })
})
