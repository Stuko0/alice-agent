import {
  AssistantRuntimeImpl,
  BaseAssistantRuntimeCore,
  ExternalStoreThreadListRuntimeCore,
  ExternalStoreThreadRuntimeCore,
  hasUpcomingMessage
} from '@assistant-ui/core/internal'
import {
  type AssistantRuntime,
  type ExternalStoreAdapter,
  type ThreadMessage,
  useRuntimeAdapters
} from '@assistant-ui/react'
import { useEffect, useMemo, useState } from 'react'

const EMPTY_ARRAY = Object.freeze([])

const shallowEqual = (a: object, b: object): boolean => {
  const aKeys = Object.keys(a)

  if (aKeys.length !== Object.keys(b).length) {
    return false
  }

  for (const key of aKeys) {
    if (a[key as keyof typeof a] !== b[key as keyof typeof b]) {
      return false
    }
  }

  return true
}

const getThreadListAdapter = (store: ExternalStoreAdapter) => store.adapters?.threadList ?? {}

export interface RepositorySyncPlan {
  /** Tracked ids that are no longer in the incoming repository. */
  deletes: string[]
  /** True when the head must be reset (O(n) walk in the repository). */
  headChanged: boolean
  /** Messages whose content or parent actually changed, in incoming order. */
  updates: Array<{ message: ThreadMessage; parentId: string | null }>
}

/**
 * Diff the runtime's repository against the incoming one.
 *
 * The old sync pushed *every* message through `addOrUpdateMessage` (a relink
 * per message), then `export()` (O(n) allocation), `resetHead` (O(n) walk) and
 * `getMessages` (O(n) rebuild) on every 33ms stream flush. Only the streaming
 * tail ever changes, so plan the work instead: unchanged messages are skipped
 * by reference, deletes come from the tracked set (no export), and the head is
 * only reset when it actually moved.
 */
export function planRepositorySync(
  tracked: ReadonlyMap<string, { message: ThreadMessage; parentId: string | null }>,
  incoming: readonly { message: ThreadMessage; parentId: string | null }[],
  currentHeadId: string | null,
  nextHeadId: string | null
): RepositorySyncPlan {
  const updates: RepositorySyncPlan['updates'] = []
  const incomingIds = new Set<string>()

  for (const item of incoming) {
    const id = item.message.id

    incomingIds.add(id)

    const previous = tracked.get(id)

    if (!previous || previous.message !== item.message || previous.parentId !== item.parentId) {
      updates.push(item)
    }
  }

  const deletes: string[] = []

  for (const id of tracked.keys()) {
    if (!incomingIds.has(id)) {
      deletes.push(id)
    }
  }

  return { deletes, headChanged: currentHeadId !== nextHeadId, updates }
}

interface RepositorySyncState {
  tracked: Map<string, { message: ThreadMessage; parentId: string | null }>
}

const syncStateByRuntime = new WeakMap<ExternalStoreThreadRuntimeCore, RepositorySyncState>()

function syncRepositoryIncrementally(
  runtime: ExternalStoreThreadRuntimeCore,
  messageRepository: NonNullable<ExternalStoreAdapter['messageRepository']>
): readonly ThreadMessage[] {
  const repository = (runtime as unknown as { repository: ExternalStoreThreadRuntimeCore['repository'] }).repository

  // One entry per id (first position, newest value): linking the same id twice
  // in one sync makes assistant-ui throw "same id already exists in the parent
  // tree" when the second parent is a descendant of the first.
  const byId = new Map<string, { message: ThreadMessage; parentId: string | null }>()
  const order: string[] = []

  for (const item of messageRepository.messages) {
    const id = item.message.id

    if (!byId.has(id)) {
      order.push(id)
    }

    byId.set(id, item)
  }

  const incoming = order.map(id => byId.get(id) as { message: ThreadMessage; parentId: string | null })
  const headId = messageRepository.headId ?? incoming.at(-1)?.message.id ?? null
  const state = syncStateByRuntime.get(runtime) ?? { tracked: new Map() }

  syncStateByRuntime.set(runtime, state)

  const plan = planRepositorySync(state.tracked, incoming, repository.headId, headId)

  for (const id of plan.deletes) {
    repository.deleteMessage(id)
    state.tracked.delete(id)
  }

  for (const { message, parentId } of plan.updates) {
    repository.addOrUpdateMessage(parentId, message)
    state.tracked.set(message.id, { message, parentId })
  }

  // deleteMessage above can move the head as a side effect, so compare the
  // live value instead of trusting the precomputed flag. resetHead trims
  // descendants, which invalidates the tracked set: drop it and let the next
  // flush re-seed (head moves are rare compared to stream deltas).
  if (repository.headId !== headId) {
    repository.resetHead(headId)
    state.tracked.clear()
  }

  return repository.getMessages()
}

class IncrementalExternalStoreThreadRuntimeCore extends ExternalStoreThreadRuntimeCore {
  override __internal_setAdapter(store: ExternalStoreAdapter): void {
    if (!store.messageRepository) {
      super.__internal_setAdapter(store)

      return
    }

    const self = this as unknown as {
      _assistantOptimisticId: null | string
      _capabilities: object
      _messages: readonly ThreadMessage[]
      _notifyEventSubscribers: (event: string, payload: object) => void
      _notifySubscribers: () => void
      _store?: ExternalStoreAdapter
    }

    if (self._store === store) {
      return
    }

    const isRunning = store.isRunning ?? false
    this.isDisabled = store.isDisabled ?? false

    const oldStore = self._store
    self._store = store

    if (this.extras !== store.extras) {
      this.extras = store.extras
    }

    const newSuggestions = store.suggestions ?? EMPTY_ARRAY

    if (!shallowEqual(this.suggestions, newSuggestions)) {
      this.suggestions = newSuggestions
    }

    const newCapabilities = {
      switchToBranch: store.setMessages !== undefined,
      switchBranchDuringRun: false,
      edit: store.onEdit !== undefined,
      reload: store.onReload !== undefined,
      cancel: store.onCancel !== undefined,
      speech: store.adapters?.speech !== undefined,
      dictation: store.adapters?.dictation !== undefined,
      voice: store.adapters?.voice !== undefined,
      unstable_copy: store.unstable_capabilities?.copy !== false,
      attachments: !!store.adapters?.attachments,
      feedback: !!store.adapters?.feedback,
      queue: false
    }

    if (!shallowEqual(self._capabilities, newCapabilities)) {
      self._capabilities = newCapabilities
    }

    if (oldStore && oldStore.isRunning === store.isRunning && oldStore.messageRepository === store.messageRepository) {
      self._notifySubscribers()

      return
    }

    if (self._assistantOptimisticId) {
      this.repository.deleteMessage(self._assistantOptimisticId)
      self._assistantOptimisticId = null
    }

    const messages = syncRepositoryIncrementally(this, store.messageRepository)

    if (messages.length > 0) {
      this.ensureInitialized()
    }

    if ((oldStore?.isRunning ?? false) !== (store.isRunning ?? false)) {
      self._notifyEventSubscribers(store.isRunning ? 'runStart' : 'runEnd', {})
    }

    if (hasUpcomingMessage(isRunning, messages)) {
      self._assistantOptimisticId = this.repository.appendOptimisticMessage(messages.at(-1)?.id ?? null, {
        role: 'assistant',
        content: []
      })
    }

    this.repository.resetHead(self._assistantOptimisticId ?? messages.at(-1)?.id ?? null)
    self._messages = this.repository.getMessages()
    self._notifySubscribers()
  }
}

class IncrementalExternalStoreRuntimeCore extends BaseAssistantRuntimeCore {
  threads: ExternalStoreThreadListRuntimeCore

  constructor(adapter: ExternalStoreAdapter) {
    super()

    this.threads = new ExternalStoreThreadListRuntimeCore(
      getThreadListAdapter(adapter),
      () => new IncrementalExternalStoreThreadRuntimeCore(this._contextProvider, adapter)
    )
  }

  setAdapter(adapter: ExternalStoreAdapter): void {
    this.threads.__internal_setAdapter(getThreadListAdapter(adapter))
    this.threads.getMainThreadRuntimeCore().__internal_setAdapter(adapter)
  }
}

export function useIncrementalExternalStoreRuntime<T extends ThreadMessage>(
  store: ExternalStoreAdapter<T>
): AssistantRuntime {
  const [runtime] = useState(() => new IncrementalExternalStoreRuntimeCore(store as ExternalStoreAdapter))

  // Only push a genuinely new adapter: an effect without deps re-notified the
  // whole assistant-ui store on every render of the consumer.
  useEffect(() => {
    runtime.setAdapter(store as ExternalStoreAdapter)
  }, [runtime, store])

  const { modelContext } = useRuntimeAdapters() ?? {}

  useEffect(() => {
    if (!modelContext) {
      return undefined
    }

    return runtime.registerModelContextProvider(modelContext)
  }, [modelContext, runtime])

  return useMemo(() => new AssistantRuntimeImpl(runtime), [runtime])
}
