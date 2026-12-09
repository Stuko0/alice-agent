// Reconnect backoff for the WhatsApp bridge.
//
// The bridge used to retry every 3s forever.  A transient stream error then
// turned into a storm (thousands of reconnects over hours, see reason 405 in
// bridge.log), which both loses inbound messages and hammers WhatsApp's
// servers.  Exponential backoff with jitter keeps a bad link from becoming a
// self-inflicted outage; the cap bounds the worst-case recovery time.

export const RECONNECT_BASE_MS = 2000;
export const RECONNECT_MAX_MS = 300000;

/**
 * Delay before reconnect attempt `attempt` (1-based).
 *
 * 2s, 4s, 8s ... capped at 5 minutes, multiplied by a 0.8-1.2 jitter so
 * multiple bridges do not synchronise their retries.
 */
export function reconnectDelayMs(attempt, random = Math.random) {
  const safeAttempt = Math.max(1, Number(attempt) || 1);
  const exp = Math.min(
    RECONNECT_BASE_MS * Math.pow(2, Math.min(safeAttempt - 1, 8)),
    RECONNECT_MAX_MS,
  );
  const jitter = 0.8 + random() * 0.4;
  return Math.round(exp * jitter);
}

/**
 * Whether a disconnect reason should reset the backoff immediately.
 * 515 means "restart requested" during the pairing handshake: that is not a
 * failure and a fast retry is expected.
 */
export function isFastReconnectReason(reason) {
  return reason === 515;
}
