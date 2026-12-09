import test from 'node:test';
import assert from 'node:assert/strict';

import {
  RECONNECT_BASE_MS,
  RECONNECT_MAX_MS,
  isFastReconnectReason,
  reconnectDelayMs,
} from './reconnect.js';

const mid = () => 0.5; // jitter 1.0, deterministic

test('first attempt waits the base delay', () => {
  assert.equal(reconnectDelayMs(1, mid), RECONNECT_BASE_MS);
});

test('delay grows exponentially', () => {
  assert.equal(reconnectDelayMs(2, mid), RECONNECT_BASE_MS * 2);
  assert.equal(reconnectDelayMs(3, mid), RECONNECT_BASE_MS * 4);
  assert.equal(reconnectDelayMs(4, mid), RECONNECT_BASE_MS * 8);
});

test('delay is capped at five minutes', () => {
  assert.equal(reconnectDelayMs(40, mid), RECONNECT_MAX_MS);
});

test('jitter stays within 20 percent of the exponential value', () => {
  const low = reconnectDelayMs(3, () => 0);
  const high = reconnectDelayMs(3, () => 0.999999);
  const base = RECONNECT_BASE_MS * 4;
  assert.ok(low >= Math.round(base * 0.8));
  assert.ok(high <= Math.round(base * 1.2));
});

test('invalid attempts fall back to the first attempt', () => {
  assert.equal(reconnectDelayMs(0, mid), RECONNECT_BASE_MS);
  assert.equal(reconnectDelayMs(undefined, mid), RECONNECT_BASE_MS);
});

test('515 is a fast restart, not a backoff failure', () => {
  assert.equal(isFastReconnectReason(515), true);
  assert.equal(isFastReconnectReason(500), false);
  assert.equal(isFastReconnectReason(undefined), false);
});
