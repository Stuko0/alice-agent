import { createContext, useContext } from 'react'

/**
 * Per-thread index of human prompts.
 *
 * `UserMessage` used to compute both the latest user id and its own ordinal by
 * walking the whole message list inside its own `useAuiState` selector. With N
 * human bubbles mounted that is O(N²) on every store notification — i.e. per
 * stream delta. The thread list builds the index once per signature change and
 * provides it here; bubbles resolve in O(1).
 */
export interface UserMessageIndex {
  latestUserId: string | null
  ordinals: ReadonlyMap<string, number>
}

export const UserMessageIndexContext = createContext<UserMessageIndex | null>(null)

/** Build the index from the thread list's `index:id:role:weight` signature. */
export function buildUserMessageIndex(signature: string): UserMessageIndex {
  const ordinals = new Map<string, number>()
  let latestUserId: string | null = null
  let ordinal = 0

  for (const row of signature.split('\n')) {
    if (!row) {
      continue
    }

    const [, id, role] = row.split(':')

    if (role === 'user' && id) {
      ordinals.set(id, ordinal)
      latestUserId = id
      ordinal += 1
    }
  }

  return { latestUserId, ordinals }
}

/** The shared index for this bubble, or null when rendered outside the list. */
export function useUserMessageIndex(messageId: string | undefined): UserMessageIndex | null {
  const index = useContext(UserMessageIndexContext)

  return index && messageId ? index : null
}
