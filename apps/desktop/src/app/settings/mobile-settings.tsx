import { useCallback, useEffect, useMemo, useState } from 'react'

import type { AliceGateway } from '@/alice'
import { Button } from '@/components/ui/button'
import { CopyButton } from '@/components/ui/copy-button'
import { useI18n } from '@/i18n'
import { AlertCircle, Clock, DeviceMobile, Link2, Loader2, QrCode, RefreshCw, ShieldCheck, Trash2 } from '@/lib/icons'
import { cn } from '@/lib/utils'
import { notify, notifyError } from '@/store/notifications'

import { EmptyState, ListRow, LoadingState, Pill, SectionHeading, SettingsContent } from './primitives'

const PAIRING_TTL_SECONDS = 300
const AUDIT_LIMIT = 100

type PairingReason = '' | 'loopback' | 'no_dashboard'

interface PairingResult {
  code: string
  expires_at: number
  host: string
  label: string
  link: string
  port: number
  profile: string
  qr: string
  reachable: boolean
  reason: PairingReason
  suggest_port: number
  tls: boolean
  warning: string
}

interface DeviceRow {
  created_at: number
  has_pubkey: boolean
  id: string
  last_seen: number
  name: string
  scopes: string[]
}

interface AuditDetail {
  all?: boolean
  chars?: number
  choice?: string
  key?: string
  name?: string
  preview?: string
  process_id?: string
  provided?: boolean
}

interface AuditEntry {
  action: string
  detail: AuditDetail
  device_id: string
  device_name: string
  method: string
  peer: string
  session_id: string
  stored_session_id: string
  ts: number
}

interface AuditStats {
  by_action: Record<string, number>
  by_device: Record<string, number>
  total: number
}

const EMPTY_STATS: AuditStats = { by_action: {}, by_device: {}, total: 0 }

// Backend action label → key under `settings.mobile.actions`.
const ACTION_KEYS: Record<string, string> = {
  answer: 'answer',
  approval: 'approval',
  config: 'config',
  image: 'image',
  'image.remove': 'imageRemove',
  prompt: 'prompt',
  'prompt (background)': 'backgroundPrompt',
  'process.stop': 'processStop',
  secret: 'secret',
  'session.branch': 'sessionBranch',
  'session.compress': 'sessionCompress',
  'session.create': 'sessionCreate',
  'session.delete': 'sessionDelete',
  'session.open': 'sessionOpen',
  'session.rename': 'sessionRename',
  'session.stop': 'sessionStop',
  steer: 'steer',
  sudo: 'sudo'
}

function formatCode(code: string): string {
  const raw = (code || '').toUpperCase()

  return raw.length === 10 ? `${raw.slice(0, 5)}-${raw.slice(5)}` : raw
}

/// The command that makes this computer dialable from the phone.
function serveCommand(port: number): string {
  return `alice serve --host 0.0.0.0 --port ${port || 9119}`
}

function formatTime(ts: number): string {
  if (!ts) {
    return ''
  }

  try {
    return new Date(ts * 1000).toLocaleString()
  } catch {
    return ''
  }
}

export interface MobileSettingsProps {
  gateway?: AliceGateway | null
  onOpenSession?: (sessionId: string) => void
}

export function MobileSettings({ gateway, onOpenSession }: MobileSettingsProps) {
  const { t } = useI18n()
  const m = t.settings.mobile
  const [devices, setDevices] = useState<DeviceRow[] | null>(null)
  const [entries, setEntries] = useState<AuditEntry[]>([])
  const [stats, setStats] = useState<AuditStats>(EMPTY_STATS)
  const [pairing, setPairing] = useState<PairingResult | null>(null)
  const [filter, setFilter] = useState('')
  const [pairingBusy, setPairingBusy] = useState(false)
  const [auditBusy, setAuditBusy] = useState(false)
  const [revoking, setRevoking] = useState<string | null>(null)
  const [showQrAnyway, setShowQrAnyway] = useState(false)
  const [now, setNow] = useState(() => Date.now())

  const loadDevices = useCallback(async () => {
    if (!gateway) {
      return
    }

    try {
      const result = await gateway.request<{ devices: DeviceRow[] }>('devices.list')
      setDevices(result?.devices ?? [])
    } catch (err) {
      setDevices([])
      notifyError(err, m.devicesFailed)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- copy is locale-stable
  }, [gateway])

  const loadAudit = useCallback(
    async (deviceId: string) => {
      if (!gateway) {
        return
      }

      setAuditBusy(true)

      try {
        const result = await gateway.request<{ entries: AuditEntry[]; stats: AuditStats }>('devices.audit', {
          device_id: deviceId || undefined,
          limit: AUDIT_LIMIT
        })

        setEntries(result?.entries ?? [])
        setStats(result?.stats ?? EMPTY_STATS)
      } catch (err) {
        setEntries([])
        setStats(EMPTY_STATS)
        notifyError(err, m.auditFailed)
      } finally {
        setAuditBusy(false)
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- copy is locale-stable
    [gateway]
  )

  useEffect(() => {
    if (!gateway) {
      setDevices([])
      setEntries([])

      return
    }

    void loadDevices()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load once per gateway
  }, [gateway])

  useEffect(() => {
    if (!gateway) {
      return
    }

    void loadAudit(filter)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-query when the filter changes
  }, [filter, gateway])

  // Only tick while a code is on screen and still alive.
  const remaining = pairing ? Math.max(0, Math.ceil(pairing.expires_at - now / 1000)) : 0

  useEffect(() => {
    if (!pairing || remaining <= 0) {
      return
    }

    const timer = window.setInterval(() => setNow(Date.now()), 1000)

    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- restart when a code appears
  }, [pairing])

  const createPairing = async () => {
    if (!gateway) {
      return
    }

    setPairingBusy(true)

    try {
      const result = await gateway.request<PairingResult>('pair.create', { ttl: PAIRING_TTL_SECONDS })
      setPairing(result)
      setShowQrAnyway(false)
      setNow(Date.now())
    } catch (err) {
      notifyError(err, m.createFailed)
    } finally {
      setPairingBusy(false)
    }
  }

  const revoke = async (device: DeviceRow) => {
    if (!gateway) {
      return
    }

    const name = device.name || device.id

    if (!window.confirm(m.revokeConfirm(name))) {
      return
    }

    setRevoking(device.id)

    try {
      await gateway.request('devices.revoke', { device_id: device.id })
      notify({ kind: 'success', message: m.revoked(name) })
      await loadDevices()
      await loadAudit(filter)
    } catch (err) {
      notifyError(err, m.revokeFailed)
    } finally {
      setRevoking(null)
    }
  }

  const refreshAudit = async () => {
    await loadDevices()
    await loadAudit(filter)
  }

  const actionLabel = useMemo(() => {
    return (action: string): string => {
      const key = ACTION_KEYS[action]

      return (key && (m.actions as Record<string, string>)[key]) || m.actions.other
    }
  }, [m])

  if (!gateway) {
    return <EmptyState description={m.unavailableDesc} title={m.unavailableTitle} />
  }

  if (devices === null) {
    return <LoadingState label={m.loading} />
  }

  const warning =
    pairing && !pairing.reachable
      ? pairing.reason === 'no_dashboard'
        ? { body: m.noDashboardDesc, title: m.noDashboardTitle }
        : { body: m.loopbackDesc, title: m.loopbackTitle }
      : null

  return (
    <SettingsContent>
      <div className="mb-5">
        <div className="flex items-center gap-2 text-[length:var(--conversation-text-font-size)] font-medium">
          <DeviceMobile className="size-4 text-muted-foreground" />
          {m.title}
        </div>
        <p className="mt-2 max-w-2xl text-[length:var(--conversation-caption-font-size)] leading-(--conversation-caption-line-height) text-(--ui-text-tertiary)">
          {m.intro}
        </p>
      </div>

      <div className="mb-6">
        <SectionHeading icon={QrCode} title={m.connectTitle} />
        <p className="mb-3 max-w-2xl text-[length:var(--conversation-caption-font-size)] leading-(--conversation-caption-line-height) text-(--ui-text-tertiary)">
          {m.connectDesc}
        </p>

        <Button disabled={pairingBusy} onClick={() => void createPairing()} size="sm">
          {pairingBusy ? <Loader2 className="animate-spin" /> : <QrCode />}
          {pairingBusy ? m.generating : pairing ? m.regenerate : m.generate}
        </Button>

        {pairing ? (
          <div className="mt-4 grid gap-4 rounded-xl border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) p-4">
            {warning ? (
              <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2.5 text-[length:var(--conversation-caption-font-size)] text-amber-600 dark:text-amber-400">
                <AlertCircle className="mt-0.5 size-4 shrink-0" />
                <div className="min-w-0">
                  <div className="font-medium">{warning.title}</div>
                  <div className="mt-0.5 leading-5">{warning.body}</div>
                  <div className="mt-2 text-(--ui-text-secondary)">{m.runThis}</div>
                  <div className="mt-1 flex items-center gap-1.5">
                    <code className="truncate rounded bg-black/30 px-2 py-1 font-mono text-[0.68rem]">
                      {serveCommand(pairing.suggest_port)}
                    </code>
                    <CopyButton appearance="icon" text={serveCommand(pairing.suggest_port)} />
                  </div>
                  <div className="mt-1 leading-5">{m.loopbackAuthHint}</div>
                  <Button
                    className="mt-2"
                    onClick={() => setShowQrAnyway(current => !current)}
                    size="xs"
                    variant="text"
                  >
                    {showQrAnyway ? m.hideQrAnyway : m.showQrAnyway}
                  </Button>
                </div>
              </div>
            ) : null}

            <div
              className={cn(
                'grid gap-4',
                (pairing.reachable || showQrAnyway) && 'sm:grid-cols-[auto_minmax(0,1fr)]'
              )}
            >
              {pairing.reachable || showQrAnyway ? (
                <div className="mx-auto sm:mx-0">
                  {pairing.qr ? (
                    <img
                      alt={m.scanHint}
                      className="size-44 rounded-md bg-white p-2"
                      draggable={false}
                      src={pairing.qr}
                    />
                  ) : (
                    <div className="grid size-44 place-items-center rounded-md border border-dashed border-(--ui-stroke-tertiary) p-3 text-center text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
                      {m.qrUnavailable}
                    </div>
                  )}
                </div>
              ) : null}

              <div className="min-w-0">
                <div className="text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">{m.manualCode}</div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className="font-mono text-lg tracking-[0.25em] text-foreground">{formatCode(pairing.code)}</span>
                  <CopyButton appearance="icon" text={formatCode(pairing.code)} />
                </div>
                <div className="mt-1 flex items-center gap-1.5 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
                  <Clock className="size-3.5" />
                  {remaining > 0 ? m.expiresIn(remaining) : m.expired}
                </div>

                {pairing.reachable || showQrAnyway ? (
                  <div className="mt-3 flex items-center gap-1.5 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
                    <Link2 className="size-3.5 shrink-0" />
                    <span className="truncate font-mono text-[0.68rem]">{pairing.link}</span>
                    <CopyButton appearance="icon" text={pairing.link} />
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}
      </div>

      <div className="mb-6">
        <SectionHeading icon={DeviceMobile} meta={String(devices.length)} title={m.devicesTitle} />
        <p className="mb-2 max-w-2xl text-[length:var(--conversation-caption-font-size)] leading-(--conversation-caption-line-height) text-(--ui-text-tertiary)">
          {m.devicesDesc}
        </p>

        {devices.length === 0 ? (
          <div className="py-4 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
            {m.devicesEmpty}
          </div>
        ) : (
          <div className="divide-y divide-(--ui-stroke-quaternary)">
            {devices.map(device => (
              <ListRow
                action={
                  <Button
                    disabled={revoking === device.id}
                    onClick={() => void revoke(device)}
                    size="sm"
                    variant="outline"
                  >
                    {revoking === device.id ? <Loader2 className="animate-spin" /> : <Trash2 />}
                    {m.revoke}
                  </Button>
                }
                description={
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[0.68rem]">{device.id}</span>
                    {(device.scopes.length ? device.scopes : [m.noScopes]).map(scope => (
                      <Pill key={scope}>{scope}</Pill>
                    ))}
                  </span>
                }
                hint={
                  <>
                    {device.last_seen ? m.lastUsed(formatTime(device.last_seen)) : m.neverUsed}
                    {device.created_at ? ` · ${m.created(formatTime(device.created_at))}` : ''}
                  </>
                }
                key={device.id}
                title={device.name || device.id}
              />
            ))}
          </div>
        )}
      </div>

      <div>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <SectionHeading icon={ShieldCheck} meta={m.totalActions(stats.total)} title={m.auditTitle} />
          <Button disabled={auditBusy} onClick={() => void refreshAudit()} size="xs" variant="ghost">
            {auditBusy ? <Loader2 className="animate-spin" /> : <RefreshCw />}
            {m.auditRefresh}
          </Button>
        </div>
        <p className="mb-3 max-w-2xl text-[length:var(--conversation-caption-font-size)] leading-(--conversation-caption-line-height) text-(--ui-text-tertiary)">
          {m.auditDesc}
        </p>

        {devices.length > 1 ? (
          <div className="mb-3 flex flex-wrap gap-1.5">
            <FilterChip active={filter === ''} label={m.allDevices} onSelect={() => setFilter('')} />
            {devices.map(device => (
              <FilterChip
                active={filter === device.id}
                key={device.id}
                label={device.name || device.id}
                onSelect={() => setFilter(device.id)}
              />
            ))}
          </div>
        ) : null}

        {entries.length === 0 ? (
          <div className="py-4 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
            {m.auditEmpty}
          </div>
        ) : (
          <ul className="divide-y divide-(--ui-stroke-quaternary)">
            {entries.map((entry, index) => {
              const sessionId = entry.stored_session_id || entry.session_id
              const detail = describeDetail(entry)

              return (
                <li
                  className="flex flex-wrap items-baseline gap-x-2 gap-y-1 py-2.5 text-[length:var(--conversation-caption-font-size)]"
                  key={`${entry.ts}-${index}`}
                >
                  <span className="font-mono text-[0.68rem] text-(--ui-text-quaternary)">{formatTime(entry.ts)}</span>
                  <span className="font-medium text-foreground">{actionLabel(entry.action)}</span>
                  <span className="text-(--ui-text-tertiary)">{entry.device_name || entry.device_id}</span>
                  {detail ? <span className="min-w-0 truncate text-(--ui-text-secondary)">{detail}</span> : null}
                  {sessionId && onOpenSession ? (
                    <button
                      className="inline-flex items-center gap-1 text-(--accent-text) underline-offset-2 hover:underline"
                      onClick={() => onOpenSession(sessionId)}
                      type="button"
                    >
                      {m.openSession}
                    </button>
                  ) : null}
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </SettingsContent>
  )
}

function describeDetail(entry: AuditEntry): string {
  const detail = entry.detail || {}

  if (detail.preview) {
    return `“${detail.preview}”`
  }

  if (detail.choice) {
    return detail.choice
  }

  if (detail.name) {
    return detail.name
  }

  if (detail.key) {
    return detail.key
  }

  if (detail.process_id) {
    return detail.process_id
  }

  if (typeof detail.chars === 'number') {
    return `${detail.chars} chars`
  }

  return ''
}

function FilterChip({ active, label, onSelect }: { active: boolean; label: string; onSelect: () => void }) {
  return (
    <button
      className={cn(
        'rounded-full border px-2 py-0.5 text-[0.68rem] transition',
        active
          ? 'border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) text-foreground'
          : 'border-(--ui-stroke-tertiary) text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover)'
      )}
      onClick={onSelect}
      type="button"
    >
      {label}
    </button>
  )
}
