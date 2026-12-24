/**
 * Deduplicate chat messages by id.
 *
 * assistant-ui's MessageRepository throws
 * "performOp/link: A message with the same id already exists in the parent
 * tree" when one id is linked twice with conflicting parents. A replayed or
 * rehydrated transcript can carry the same message id more than once (the old
 * session-replay bug wrote whole turns repeatedly), so the runtime adapter must
 * never see duplicates.
 *
 * The LAST occurrence wins (it is the freshest state) while the FIRST position
 * is kept, so parent-before-child order is preserved.
 */
export function dedupeMessagesById<T extends { id: string }>(
  messages: readonly T[]
): { messages: T[]; dropped: number } {
  if (!messages.length) {
    return { dropped: 0, messages: [] }
  }

  const order: string[] = []
  const byId = new Map<string, T>()

  for (const message of messages) {
    const id = String(message.id ?? '')

    if (!id) {
      continue
    }

    if (!byId.has(id)) {
      order.push(id)
    }

    byId.set(id, message)
  }

  const dropped = messages.length - order.length

  if (dropped === 0) {
    return { dropped: 0, messages: messages as T[] }
  }

  return { dropped, messages: order.map(id => byId.get(id) as T) }
}
