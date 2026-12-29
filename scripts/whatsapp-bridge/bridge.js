#!/usr/bin/env node
/**
 * Alice Agent WhatsApp Bridge
 *
 * Standalone Node.js process that connects to WhatsApp via Baileys
 * and exposes HTTP endpoints for the Python gateway adapter.
 *
 * Endpoints (matches gateway/platforms/whatsapp.py expectations):
 *   GET  /messages       - Long-poll for new incoming messages
 *   POST /send           - Send a message { chatId, message, replyTo? }
 *   POST /edit           - Edit a sent message { chatId, messageId, message }
 *   POST /send-media     - Send media natively { chatId, filePath, mediaType?, caption?, fileName? }
 *   POST /typing         - Send typing indicator { chatId }
 *   GET  /chat/:id       - Get chat info
 *   GET  /health         - Health check
 *
 * Usage:
 *   node bridge.js --port 3000 --session ~/.alice/whatsapp/session
 */

import { makeWASocket, useMultiFileAuthState, DisconnectReason, fetchLatestBaileysVersion, downloadMediaMessage } from '@whiskeysockets/baileys';
import express from 'express';
import { Boom } from '@hapi/boom';
import pino from 'pino';
import path from 'path';
import { mkdirSync, readFileSync, writeFileSync, existsSync, readdirSync, unlinkSync } from 'fs';
import { fileURLToPath } from 'url';
import { randomBytes, createHash } from 'crypto';
import { execSync } from 'child_process';
import { tmpdir } from 'os';
import qrcode from 'qrcode-terminal';
import { matchesAllowedUser, parseAllowedUsers } from './allowlist.js';
import { createOutboundIdTracker } from './outbound_ids.js';
import { classifyOwnerMessageGate } from './owner_message_gate.js';
import { reconnectDelayMs, isFastReconnectReason } from './reconnect.js';
import { wrapSocket } from 'baileys-antiban';

// Parse CLI args
const args = process.argv.slice(2);
function getArg(name, defaultVal) {
  const idx = args.indexOf(`--${name}`);
  return idx !== -1 && args[idx + 1] ? args[idx + 1] : defaultVal;
}

const WHATSAPP_DEBUG =
  typeof process !== 'undefined' &&
  process.env &&
  typeof process.env.WHATSAPP_DEBUG === 'string' &&
  ['1', 'true', 'yes', 'on'].includes(process.env.WHATSAPP_DEBUG.toLowerCase());

// Opt-in: when true (and WHATSAPP_MODE === 'bot'), fromMe inbound messages
// that are NOT echoes of our own /send or /send-media calls are forwarded
// to the Python adapter with `fromOwner: true`. This lets plugins detect
// "owner just typed in this customer chat" — needed for handover / sliding
// TTL flows. Default OFF: existing deployments see no behavior change.
//
// Heuristic limitation: we distinguish bot-API-sent from owner-typed by
// looking up `key.id` in `recentlySentIds` (populated when /send returns).
// On bridge restart that set is empty, so a few in-flight bot replies may
// briefly look like owner-typed until they age out. Acceptable; we don't
// persist the set.
const FORWARD_OWNER_MESSAGES =
  typeof process !== 'undefined' &&
  process.env &&
  typeof process.env.WHATSAPP_FORWARD_OWNER_MESSAGES === 'string' &&
  ['1', 'true', 'yes', 'on'].includes(process.env.WHATSAPP_FORWARD_OWNER_MESSAGES.toLowerCase());

const PORT = parseInt(getArg('port', '3000'), 10);
const SESSION_DIR = getArg('session', path.join(process.env.HOME || '~', '.alice', 'whatsapp', 'session'));
// Cache directories: the Python gateway passes the profile-aware paths via
// env (ALICE_HOME-aware, new cache/ layout).  Fall back to the legacy
// hardcoded locations for bridges launched outside the gateway.
const IMAGE_CACHE_DIR = process.env.ALICE_IMAGE_CACHE_DIR
  || path.join(process.env.HOME || '~', '.alice', 'image_cache');
const DOCUMENT_CACHE_DIR = process.env.ALICE_DOCUMENT_CACHE_DIR
  || path.join(process.env.HOME || '~', '.alice', 'document_cache');
const AUDIO_CACHE_DIR = process.env.ALICE_AUDIO_CACHE_DIR
  || path.join(process.env.HOME || '~', '.alice', 'audio_cache');

// Self-hash of this script file.  Reported in /health so the Python gateway
// can detect a running bridge that predates the current bridge.js and
// restart it instead of silently reusing stale code (stale-bridge trap:
// `alice update` updates bridge.js on disk but a long-lived bridge process
// keeps serving the old behavior forever).
let SCRIPT_HASH = '';
try {
  SCRIPT_HASH = createHash('sha256')
    .update(readFileSync(fileURLToPath(import.meta.url)))
    .digest('hex')
    .slice(0, 16);
} catch {}
const PAIR_ONLY = args.includes('--pair-only');
const WHATSAPP_MODE = getArg('mode', process.env.WHATSAPP_MODE || 'self-chat'); // "bot" or "self-chat"
const ALLOWED_USERS = parseAllowedUsers(process.env.WHATSAPP_ALLOWED_USERS || '');
const DEFAULT_REPLY_PREFIX = '🌹 *Alice Agent*\n────────────\n';
const REPLY_PREFIX = process.env.WHATSAPP_REPLY_PREFIX === undefined
  ? DEFAULT_REPLY_PREFIX
  : process.env.WHATSAPP_REPLY_PREFIX.replace(/\\n/g, '\n');
const MAX_MESSAGE_LENGTH = parseInt(process.env.WHATSAPP_MAX_MESSAGE_LENGTH || '4096', 10);
const CHUNK_DELAY_MS = parseInt(process.env.WHATSAPP_CHUNK_DELAY_MS || '300', 10);
// Per-call timeout for sock.sendMessage(). Baileys occasionally hangs forever
// when uploading media to WhatsApp servers (and, less often, on text sends),
// which pins the bridge's HTTP handler until the upstream aiohttp timeout
// fires. Fail fast instead so the gateway can surface a real error and retry.
const SEND_TIMEOUT_MS = parseInt(process.env.WHATSAPP_SEND_TIMEOUT_MS || '60000', 10);

// --- Agent group (owner messages Alice here instead of the self-chat) ---
// The JID is the authoritative signal; the name is only a fallback for
// existing deployments that never pinned one.  Pinning the JID avoids the
// silent-drop trap where WhatsApp recreates a group (new JID, same subject)
// and the bridge keeps comparing against the old one.
const AGENT_GROUP_NAME = process.env.WHATSAPP_AGENT_GROUP || 'Alice Agent';
const AGENT_GROUP_JID = (process.env.WHATSAPP_AGENT_GROUP_JID || '').trim();
let agentGroupJid = null;
let agentGroupMatches = [];
let agentGroupSource = 'none';
let agentGroupResolvedAt = null;

// --- Inbound telemetry -------------------------------------------------
// Counters are always kept (cheap); detailed per-message lines are only
// emitted for messages that can plausibly reach Alice (fromMe, or the agent
// group) so a busy personal WhatsApp doesn't flood the log with strangers.
// `WHATSAPP_DEBUG=true` restores full verbosity.
const stats = {
  received: 0,
  queued: 0,
  delivered: 0,
  dropped: 0,
  droppedReasons: {},
  // Drops that could plausibly have been addressed to Alice (fromMe, or a
  // message in the agent group).  `droppedReasons` also counts strangers in
  // self-chat mode, which is normal and must not raise an alert.
  droppedRelevant: 0,
  droppedRelevantReasons: {},
  lastReceivedAt: null,
  lastInboundAt: null,
  lastQueuedAt: null,
  lastDeliveredAt: null,
  lastDropAt: null,
  reconnects: 0,
  connectedAt: null,
  lastDisconnectReason: null,
};

const loggedDropKeys = new Set();

function noteDrop(reason, meta = {}) {
  stats.dropped += 1;
  stats.droppedReasons[reason] = (stats.droppedReasons[reason] || 0) + 1;
  stats.lastDropAt = new Date().toISOString();
  const interesting = meta.interesting === true;
  if (interesting) {
    stats.droppedRelevant += 1;
    stats.droppedRelevantReasons[reason] =
      (stats.droppedRelevantReasons[reason] || 0) + 1;
  }
  if (!interesting && !WHATSAPP_DEBUG) return;
  // `once` keeps a chatty-but-relevant signal (owner messages in every other
  // group) from flooding the log; the counters still count every occurrence.
  if (meta.once) {
    const key = `${reason}:${meta.chatId || ''}`;
    if (loggedDropKeys.has(key)) return;
    loggedDropKeys.add(key);
  }
  try {
    const { interesting: _ignored, once: _once, ...payload } = meta;
    console.log(JSON.stringify({ event: 'ignored', reason, ...payload }));
  } catch {}
}

// --- baileys-antiban (Gaussian rate limiting, warmup, session health) ---
// conservative preset suits a low-volume personal assistant. warmupDays: 0
// because this is an EXISTING number (chat history + contacts) used as a
// personal assistant today — a warmup ramp would throttle replies to ~15s+
// on day 1 for little anti-ban benefit at this volume. Anti-ban is carried
// by the rate limiter + typing/jitter below + autoPauseAt high-risk.
const ANTIBAN_CONFIG = {
  preset: 'conservative',
  maxPerMinute: 15,
  warmupDays: 0,
  autoPauseAt: 'high',
};

// Gaussian random via Box-Muller, clamped to [min, max].
function gaussianRandom(mean, std, min, max) {
  let u = 0; let v = 0;
  while (u === 0) u = Math.random();
  while (v === 0) v = Math.random();
  const n = Math.sqrt(-2.0 * Math.log(u)) * Math.cos(2.0 * Math.PI * v);
  let val = mean + n * std;
  if (min != null) val = Math.max(min, val);
  if (max != null) val = Math.min(max, val);
  return val;
}

// Resolve the designated agent group.  Order of precedence:
//   1. WHATSAPP_AGENT_GROUP_JID (explicit, survives renames and recreation)
//   2. group subject === WHATSAPP_AGENT_GROUP (legacy fallback)
// Re-run periodically so a group recreated while the bridge is up is picked
// up without waiting for the next reconnect.
let agentGroupTimer = null;

async function resolveAgentGroup() {
  if (!sock) return;
  try {
    const groups = await sock.groupFetchAllParticipating();
    const all = Object.values(groups || {});
    const byName = all.filter(
      (g) => (g.subject || '').trim().toLowerCase() === AGENT_GROUP_NAME.trim().toLowerCase(),
    );
    agentGroupMatches = byName.map((g) => ({ id: g.id, subject: g.subject }));

    if (AGENT_GROUP_JID) {
      const present = all.some((g) => g.id === AGENT_GROUP_JID);
      agentGroupJid = AGENT_GROUP_JID;
      agentGroupSource = present ? 'config-jid' : 'config-jid-unverified';
      if (!present) {
        console.log(
          `⚠️ Agent group JID ${AGENT_GROUP_JID} is not in the participating list ` +
          `(it may have been recreated). Keeping it, but owner messages from any ` +
          `other group will be reported as dropped.`,
        );
      } else {
        console.log(`👥 Agent group (JID) resolved: ${agentGroupJid}`);
      }
    } else if (byName.length) {
      agentGroupJid = byName[0].id;
      agentGroupSource = 'name';
      if (byName.length > 1) {
        console.log(
          `⚠️ ${byName.length} groups are named "${AGENT_GROUP_NAME}": ` +
          `${byName.map((g) => g.id).join(', ')}. Using ${agentGroupJid}. ` +
          `Pin WHATSAPP_AGENT_GROUP_JID to remove the ambiguity.`,
        );
      } else {
        console.log(`👥 Agent group "${AGENT_GROUP_NAME}" resolved: ${agentGroupJid}`);
      }
    } else {
      agentGroupJid = null;
      agentGroupSource = 'none';
      console.log(`⚠️ Agent group "${AGENT_GROUP_NAME}" not found — group routing off (self-chat still works).`);
    }
    agentGroupResolvedAt = new Date().toISOString();
  } catch (err) {
    // Do not blank a previously resolved JID on a transient fetch failure.
    agentGroupSource = agentGroupJid ? agentGroupSource : 'error';
    console.warn('[bridge] Failed to resolve agent group:', err.message);
  }
}

function scheduleAgentGroupRefresh() {
  if (agentGroupTimer) clearInterval(agentGroupTimer);
  agentGroupTimer = setInterval(() => {
    resolveAgentGroup().catch(() => {});
  }, 10 * 60 * 1000);
  if (agentGroupTimer.unref) agentGroupTimer.unref();
}

// --- Send queue: serialise all sock.sendMessage() calls across concurrent
//     HTTP handlers so a single Baileys socket never has overlapping sends.
//     Overlapping sends are the root cause of cross-chat contamination
//     (#33360) — the WhatsApp protocol-level routing can misdeliver when
//     two sendMessage() Promises race on the same socket. ---
let _sendQueue = Promise.resolve();

function enqueueSend(fn) {
  const task = _sendQueue.then(() => fn(), () => fn());
  _sendQueue = task.catch(() => {});
  return task;
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function sendWithTimeout(chatId, payload, timeoutMs = SEND_TIMEOUT_MS) {
  let timer;
  const timeoutPromise = new Promise((_, reject) => {
    timer = setTimeout(
      () => reject(new Error(`sendMessage timed out after ${timeoutMs / 1000}s`)),
      timeoutMs,
    );
  });
  return enqueueSend(() =>
    // Pass an explicit `{}` options arg: baileys-antiban's wrapped sendMessage
    // reads `options.circuitBreaker` without guarding `options === undefined`
    // (Baileys treats the 3rd arg as optional), which would throw a TypeError.
    Promise.race([sock.sendMessage(chatId, payload, {}), timeoutPromise])
      .finally(() => clearTimeout(timer))
  );
}

function formatOutgoingMessage(message) {
  // In bot mode, messages come from a different number so the prefix is
  // redundant — the sender identity is already clear.  Only prepend in
  // self-chat mode where bot and user share the same number.
  if (WHATSAPP_MODE !== 'self-chat') return message;
  return REPLY_PREFIX ? `${REPLY_PREFIX}${message}` : message;
}

function splitLongMessage(message, maxLength = MAX_MESSAGE_LENGTH) {
  const text = String(message || '');
  if (!text) return [];
  if (!Number.isFinite(maxLength) || maxLength < 1 || text.length <= maxLength) {
    return [text];
  }

  const chunks = [];
  let remaining = text;
  while (remaining.length > maxLength) {
    let splitAt = remaining.lastIndexOf('\n', maxLength);
    if (splitAt < Math.floor(maxLength / 2)) {
      splitAt = remaining.lastIndexOf(' ', maxLength);
    }
    if (splitAt < 1) splitAt = maxLength;

    chunks.push(remaining.slice(0, splitAt).trimEnd());
    remaining = remaining.slice(splitAt).trimStart();
  }
  if (remaining) chunks.push(remaining);
  return chunks;
}

function trackSentMessageId(sent) {
  rememberSentId(sent?.key?.id);
}

function normalizeWhatsAppId(value) {
  if (!value) return '';
  return String(value).replace(':', '@');
}

function getMessageContent(msg) {
  const content = msg?.message || {};
  if (content.ephemeralMessage?.message) return content.ephemeralMessage.message;
  if (content.viewOnceMessage?.message) return content.viewOnceMessage.message;
  if (content.viewOnceMessageV2?.message) return content.viewOnceMessageV2.message;
  if (content.documentWithCaptionMessage?.message) return content.documentWithCaptionMessage.message;
  if (content.templateMessage?.hydratedTemplate) return content.templateMessage.hydratedTemplate;
  if (content.buttonsMessage) return content.buttonsMessage;
  if (content.listMessage) return content.listMessage;
  return content;
}

function getContextInfo(messageContent) {
  if (!messageContent || typeof messageContent !== 'object') return {};
  for (const value of Object.values(messageContent)) {
    if (value && typeof value === 'object' && value.contextInfo) {
      return value.contextInfo;
    }
  }
  return {};
}

mkdirSync(SESSION_DIR, { recursive: true });

// Build LID → phone reverse map from session files (lid-mapping-{phone}.json)
function buildLidMap() {
  const map = {};
  try {
    for (const f of readdirSync(SESSION_DIR)) {
      const m = f.match(/^lid-mapping-(\d+)\.json$/);
      if (!m) continue;
      const phone = m[1];
      const lid = JSON.parse(readFileSync(path.join(SESSION_DIR, f), 'utf8'));
      if (lid) map[String(lid)] = phone;
    }
  } catch {}
  return map;
}
let lidToPhone = buildLidMap();

const logger = pino({ level: 'warn' });

// Message queue for polling
const messageQueue = [];
const MAX_QUEUE_SIZE = 100;

// Track recently sent message IDs.  Two purposes:
//   1. Prevent echo-back loops with media in self-chat mode.
//   2. (When WHATSAPP_FORWARD_OWNER_MESSAGES=true) distinguish our own
//      bot-API outbound messages from owner-typed messages on the linked
//      device so we can forward only the latter.
// Capacity bounded (see outbound_ids.js) to keep memory flat under
// sustained sending.
const recentlySentIds = createOutboundIdTracker(512);

function rememberSentId(id) {
  recentlySentIds.remember(id);
}

let sock = null;
let connectionState = 'disconnected';
let socketGeneration = 0;
let reconnectAttempt = 0;
let reconnectTimer = null;
let stableTimer = null;

const STABLE_RESET_MS = 60000;

function scheduleReconnect(rawReason) {
  if (reconnectTimer) return;
  reconnectAttempt += 1;
  stats.reconnects += 1;
  stats.lastDisconnectReason = rawReason ?? null;
  // 515 is a protocol handshake restart, not a failure; retry quickly.
  const delay = isFastReconnectReason(rawReason) ? 1000 : reconnectDelayMs(reconnectAttempt);
  console.log(
    `⚠️  Connection closed (reason: ${rawReason}). ` +
    `Reconnecting in ${Math.max(1, Math.round(delay / 1000))}s (attempt ${reconnectAttempt})...`,
  );
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    startSocket().catch((err) => {
      console.error('[bridge] startSocket failed:', err?.message || err);
      scheduleReconnect('start-error');
    });
  }, delay);
  if (reconnectTimer.unref) reconnectTimer.unref();
}

async function startSocket() {
  const generation = ++socketGeneration;
  connectionState = 'connecting';

  // Tear down the previous socket before opening a new one.  Without this the
  // old socket keeps its listeners and can schedule its own reconnect on a
  // late close event, which is how a single disconnect turned into a
  // thousands-of-reconnects storm (reason 405).
  if (sock) {
    try { sock.ev.removeAllListeners(); } catch {}
    try { sock.end(new Error('bridge reconnect')); } catch {}
    sock = null;
  }
  if (stableTimer) { clearTimeout(stableTimer); stableTimer = null; }

  const { state, saveCreds } = await useMultiFileAuthState(SESSION_DIR);
  const { version } = await fetchLatestBaileysVersion();

  const socket = wrapSocket(makeWASocket({
    version,
    auth: state,
    logger,
    printQRInTerminal: false,
    browser: ['Alice Agent', 'Chrome', '120.0'],
    syncFullHistory: false,
    markOnlineOnConnect: false,
    // Required for Baileys 7.x: without this, incoming messages that need
    // E2EE session re-establishment are silently dropped (msg.message === null)
    getMessage: async (key) => {
      // We don't maintain a message store, so return a placeholder.
      // This is enough for Baileys to complete the retry handshake.
      return { conversation: '' };
    },
  }), ANTIBAN_CONFIG);
  sock = socket;

  // WhatsApp group chats rarely emit DELIVERY_ACK / READ (status 3/4) to
  // linked-device sessions. Without any receipt, baileys-antiban's
  // DeliveryTracker measures 0% delivery, logs "possible soft ban" and
  // permanently throttles to 25%. Treat SERVER_ACK (status 2) on our own
  // outbound group messages as a delivery signal — DeliveryTracker only
  // records IDs it already saw via afterSend(), so this cannot inflate
  // delivery for messages that were never sent. DMs still use 3/4 receipts.
  socket.ev.on('messages.update', (updates) => {
    for (const update of updates || []) {
      const status = update?.update?.status;
      const jid = update?.key?.remoteJid || '';
      if (status === 2 && jid.endsWith('@g.us') && update?.key?.id) {
        socket.antiban?.onDeliveryReceipt(update.key.id);
      }
    }
  });

  const isCurrent = () => generation === socketGeneration;

  socket.ev.on('creds.update', () => { saveCreds(); lidToPhone = buildLidMap(); });

  socket.ev.on('connection.update', (update) => {
    if (!isCurrent()) return;
    const { connection, lastDisconnect, qr } = update;

    if (qr) {
      console.log('\n📱 Scan this QR code with WhatsApp on your phone:\n');
      qrcode.generate(qr, { small: true });
      console.log('\nWaiting for scan...\n');
    }

    if (connection === 'close') {
      const reason = new Boom(lastDisconnect?.error)?.output?.statusCode;
      connectionState = 'disconnected';
      if (stableTimer) { clearTimeout(stableTimer); stableTimer = null; }

      if (reason === DisconnectReason.loggedOut) {
        console.log('❌ Logged out. Delete session and restart to re-authenticate.');
        process.exit(1);
      } else {
        scheduleReconnect(reason);
      }
    } else if (connection === 'open') {
      connectionState = 'connected';
      stats.connectedAt = new Date().toISOString();
      console.log('✅ WhatsApp connected!');
      resolveAgentGroup().catch(() => {});
      scheduleAgentGroupRefresh();
      // Only reset the backoff once the connection has actually stayed up;
      // an immediate reset would restore the 2s hammer on a flapping link.
      if (stableTimer) clearTimeout(stableTimer);
      stableTimer = setTimeout(() => { reconnectAttempt = 0; }, STABLE_RESET_MS);
      if (stableTimer.unref) stableTimer.unref();
      if (PAIR_ONLY) {
        console.log('✅ Pairing complete. Credentials saved.');
        // Give Baileys a moment to flush creds, then exit cleanly
        setTimeout(() => process.exit(0), 2000);
      }
    }
  });

  socket.ev.on('messages.upsert', async ({ messages, type }) => {
    if (!isCurrent()) return;
    // In self-chat mode, your own messages commonly arrive as 'append' rather
    // than 'notify'. Accept both and filter agent echo-backs below.
    if (type !== 'notify' && type !== 'append') return;

    const botIds = Array.from(new Set([
      normalizeWhatsAppId(socket.user?.id),
      normalizeWhatsAppId(socket.user?.lid),
    ].filter(Boolean)));

    for (const msg of messages) {
      stats.received += 1;
      stats.lastReceivedAt = new Date().toISOString();
      const _remoteJid = msg.key?.remoteJid || '';
      if (msg.key?.fromMe || (agentGroupJid && _remoteJid === agentGroupJid)) {
        stats.lastInboundAt = stats.lastReceivedAt;
      }

      if (!msg.message) {
        // A null message means decryption failed or the payload had no
        // content Baileys could resolve. This used to be silent unless
        // WHATSAPP_DEBUG was on, which made "inbound looks dead" impossible
        // to tell apart from "messages never arrived".
        const fromMe = !!msg.key?.fromMe;
        const remote = msg.key?.remoteJid || '';
        noteDrop('no_message', {
          type,
          fromMe,
          chatId: remote,
          messageId: msg.key?.id,
          stubType: msg.messageStubType || null,
          interesting: fromMe || (remote && agentGroupJid && remote === agentGroupJid),
          once: true,
        });
        continue;
      }

      const chatId = msg.key.remoteJid || '';
      const senderId = msg.key.participant || chatId;
      const isGroup = chatId.endsWith('@g.us');
      const senderNumber = senderId.replace(/@.*/, '');
      const inAgentGroup = !!agentGroupJid && isGroup && chatId === agentGroupJid;
      const myNumber = (socket.user?.id || '').replace(/:.*@/, '@').replace(/@.*/, '');
      const myLid = (socket.user?.lid || '').replace(/:.*@/, '@').replace(/@.*/, '');
      const chatNumber = chatId.replace(/@.*/, '');
      const isSelfChat = !isGroup && (
        (myNumber && chatNumber === myNumber) || (myLid && chatNumber === myLid)
      );
      // Relevant = a message Alice could plausibly have been addressed in.
      // A fromMe DM to a contact is the owner talking to someone else and must
      // not raise an alert; a fromMe message in ANY group could be a recreated
      // agent group, so it stays relevant.
      const interesting = inAgentGroup || isSelfChat || (!!msg.key.fromMe && isGroup);

      if (WHATSAPP_DEBUG || interesting) {
        try {
          console.log(JSON.stringify({
            event: 'inbound', type,
            fromMe: !!msg.key.fromMe, chatId,
            senderId,
            messageKeys: Object.keys(msg.message || {}),
            agentGroup: inAgentGroup,
          }));
        } catch {}
      }

      // Handle fromMe messages based on mode
      let fromOwner = false;
      if (msg.key.fromMe) {
        if (chatId.includes('status')) {
          noteDrop('status_broadcast', { type, chatId, interesting: false });
          continue;
        }
        if (isGroup) {
          // Only the designated agent group is treated as an owner input
          // channel; every other group is ignored.
          if (!inAgentGroup) {
            noteDrop('group_not_agent_group', {
              type, chatId, senderId,
              agentGroupJid,
              messageId: msg.key.id,
              interesting: true,
              once: true,
            });
            continue;
          }
          fromOwner = true;
        } else if (WHATSAPP_MODE === 'bot') {
          // Bot mode: separate bot number. fromMe inbound is either
          //   (a) an echo of our own /send (recentlySentIds will catch it), or
          //   (b) a message the owner typed from their own phone using the
          //       linked-device session.
          //
          // We always drop (a). We drop (b) too unless the operator opts in
          // via WHATSAPP_FORWARD_OWNER_MESSAGES so existing deployments see
          // no behavior change. When opted in, we still gate on the
          // customer chatId allowlist — without that gate, any contact
          // the owner replied to would leak into Alice and trigger
          // implicit handover. See `owner_message_gate.js`.
          const decision = classifyOwnerMessageGate({
            fromMe: true,
            fromOwnerEnabled: FORWARD_OWNER_MESSAGES,
            recentlySent: recentlySentIds,
            allowlistMatches: (id) => matchesAllowedUser(id, ALLOWED_USERS, SESSION_DIR),
            messageId: msg.key.id,
            chatId,
          });
          if (decision.action === 'drop_echo') {
            noteDrop('agent_echo', { type, chatId, messageId: msg.key.id, interesting: false });
            continue;
          }
          if (decision.action === 'drop_disabled') {
            noteDrop('owner_message_forwarding_disabled', { type, chatId, senderId, interesting: false });
            continue;
          }
          if (decision.action === 'drop_allowlist') {
            noteDrop('allowlist_mismatch_owner_chat', { type, chatId, senderId, interesting: true });
            continue;
          }
          fromOwner = true;
        } else {
          // Self-chat mode: only allow messages in the user's own self-chat.
          // WhatsApp now uses LID (Linked Identity Device) format: 67427329167522@lid
          // AND classic format: 34652029134@s.whatsapp.net
          // socket.user has both: { id: "number:10@s.whatsapp.net", lid: "lid_number:10@lid" }
          if (!isSelfChat) {
            noteDrop('self_chat_not_self', {
              type, chatId, senderId,
              myNumber, myLid,
              interesting,
            });
            continue;
          }
        }
      }

      // Handle !fromMe messages (from other people) based on mode.
      // Self-chat mode only responds to the user's own messages to
      // themselves — stranger DMs / group pings must never reach the
      // Python gateway, otherwise a pairing-code reply fires in response
      // to arbitrary incoming messages (#8389).
      if (!msg.key.fromMe) {
        if (WHATSAPP_MODE === 'self-chat') {
          noteDrop('self_chat_mode_rejects_non_self', {
            type, chatId, senderId, interesting,
          });
          continue;
        }
        if (!matchesAllowedUser(senderId, ALLOWED_USERS, SESSION_DIR)) {
          noteDrop('allowlist_mismatch', { type, chatId, senderId, interesting });
          continue;
        }
      }

      const messageContent = getMessageContent(msg);
      const contextInfo = getContextInfo(messageContent);
      const mentionedIds = Array.from(new Set((contextInfo?.mentionedJid || []).map(normalizeWhatsAppId).filter(Boolean)));
      const quotedMessageId = contextInfo?.stanzaId || null;
      const quotedParticipant = normalizeWhatsAppId(contextInfo?.participant || '') || null;
      const quotedRemoteJid = normalizeWhatsAppId(contextInfo?.remoteJid || '') || null;
      const hasQuotedMessage = !!contextInfo?.quotedMessage;

      // Extract message body
      let body = '';
      let hasMedia = false;
      let mediaType = '';
      const mediaUrls = [];

      if (messageContent.conversation) {
        body = messageContent.conversation;
      } else if (messageContent.extendedTextMessage?.text) {
        body = messageContent.extendedTextMessage.text;
      } else if (messageContent.imageMessage) {
        body = messageContent.imageMessage.caption || '';
        hasMedia = true;
        mediaType = 'image';
        try {
          const buf = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });
          const mime = messageContent.imageMessage.mimetype || 'image/jpeg';
          const extMap = { 'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'image/gif': '.gif' };
          const ext = extMap[mime] || '.jpg';
          mkdirSync(IMAGE_CACHE_DIR, { recursive: true });
          const filePath = path.join(IMAGE_CACHE_DIR, `img_${randomBytes(6).toString('hex')}${ext}`);
          writeFileSync(filePath, buf);
          mediaUrls.push(filePath);
        } catch (err) {
          console.error('[bridge] Failed to download image:', err.message);
        }
      } else if (messageContent.videoMessage) {
        body = messageContent.videoMessage.caption || '';
        hasMedia = true;
        mediaType = 'video';
        try {
          const buf = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });
          const mime = messageContent.videoMessage.mimetype || 'video/mp4';
          const ext = mime.includes('mp4') ? '.mp4' : '.mkv';
          mkdirSync(DOCUMENT_CACHE_DIR, { recursive: true });
          const filePath = path.join(DOCUMENT_CACHE_DIR, `vid_${randomBytes(6).toString('hex')}${ext}`);
          writeFileSync(filePath, buf);
          mediaUrls.push(filePath);
        } catch (err) {
          console.error('[bridge] Failed to download video:', err.message);
        }
      } else if (messageContent.audioMessage || messageContent.pttMessage) {
        hasMedia = true;
        mediaType = messageContent.pttMessage ? 'ptt' : 'audio';
        try {
          const audioMsg = messageContent.pttMessage || messageContent.audioMessage;
          const buf = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });
          const mime = audioMsg.mimetype || 'audio/ogg';
          const ext = mime.includes('ogg') ? '.ogg' : mime.includes('mp4') ? '.m4a' : '.ogg';
          mkdirSync(AUDIO_CACHE_DIR, { recursive: true });
          const filePath = path.join(AUDIO_CACHE_DIR, `aud_${randomBytes(6).toString('hex')}${ext}`);
          writeFileSync(filePath, buf);
          mediaUrls.push(filePath);
        } catch (err) {
          console.error('[bridge] Failed to download audio:', err.message);
        }
      } else if (messageContent.documentMessage) {
        body = messageContent.documentMessage.caption || '';
        hasMedia = true;
        mediaType = 'document';
        const fileName = messageContent.documentMessage.fileName || 'document';
        try {
          const buf = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });
          mkdirSync(DOCUMENT_CACHE_DIR, { recursive: true });
          const safeFileName = path.basename(fileName).replace(/[^a-zA-Z0-9._-]/g, '_');
          const filePath = path.join(DOCUMENT_CACHE_DIR, `doc_${randomBytes(6).toString('hex')}_${safeFileName}`);
          writeFileSync(filePath, buf);
          mediaUrls.push(filePath);
        } catch (err) {
          console.error('[bridge] Failed to download document:', err.message);
        }
      }

      // For media without caption, use a placeholder so the API message is never empty
      if (hasMedia && !body) {
        body = `[${mediaType} received]`;
      }

      // Ignore Alice' own reply messages in self-chat mode to avoid loops.
      if (msg.key.fromMe && ((REPLY_PREFIX && body.startsWith(REPLY_PREFIX)) || recentlySentIds.has(msg.key.id))) {
        noteDrop('agent_echo', {
          type, chatId, messageId: msg.key.id, interesting,
        });
        continue;
      }

      // Skip empty messages. Protocol envelopes (read receipts, key
      // distribution, edits) carry no user text and are not a routing fault;
      // counting them as `empty` made the status warn on normal traffic.
      if (!body && !hasMedia) {
        const messageKeys = Object.keys(msg.message || {});
        const protocolOnly = messageKeys.every((key) =>
          key === 'protocolMessage'
          || key === 'senderKeyDistributionMessage'
          || key === 'messageContextInfo'
        );
        noteDrop(protocolOnly ? 'protocol_message' : 'empty', {
          type, chatId, senderId,
          messageKeys,
          interesting: protocolOnly ? false : interesting,
        });
        continue;
      }

      const event = {
        messageId: msg.key.id,
        chatId,
        senderId,
        senderName: msg.pushName || senderNumber,
        chatName: isGroup ? (chatId.split('@')[0]) : (msg.pushName || senderNumber),
        isGroup,
        body,
        hasMedia,
        mediaType,
        mediaUrls,
        mentionedIds,
        quotedMessageId,
        quotedParticipant,
        quotedRemoteJid,
        hasQuotedMessage,
        botIds,
        timestamp: msg.messageTimestamp,
        fromOwner,
      };

      messageQueue.push(event);
      stats.queued += 1;
      stats.lastQueuedAt = new Date().toISOString();
      if (messageQueue.length > MAX_QUEUE_SIZE) {
        // Dropping the oldest queued message is itself a loss; count it so
        // /health never reports "all good" while messages were discarded.
        messageQueue.shift();
        noteDrop('queue_overflow', { chatId, interesting: true });
      }
      console.log(JSON.stringify({
        event: 'queued',
        messageId: event.messageId,
        chatId,
        isGroup,
        fromOwner,
        hasMedia,
        bodyChars: body.length,
      }));
    }
  });
}

// HTTP server
const app = express();
app.use(express.json());

// Host-header validation — defends against DNS rebinding.
// The bridge binds loopback-only (127.0.0.1) but a victim browser on
// the same machine could be tricked into fetching from an attacker
// hostname that TTL-flips to 127.0.0.1. Reject any request whose Host
// header doesn't resolve to a loopback alias.
// See GHSA-ppp5-vxwm-4cf7.
const _ACCEPTED_HOST_VALUES = new Set([
  'localhost',
  '127.0.0.1',
  '[::1]',
  '::1',
]);

app.use((req, res, next) => {
  const raw = (req.headers.host || '').trim();
  if (!raw) {
    return res.status(400).json({ error: 'Missing Host header' });
  }
  // Strip port suffix: "localhost:3000" → "localhost"
  const hostOnly = (raw.includes(':')
    ? raw.substring(0, raw.lastIndexOf(':'))
    : raw
  ).replace(/^\[|\]$/g, '').toLowerCase();
  if (!_ACCEPTED_HOST_VALUES.has(hostOnly)) {
    return res.status(400).json({
      error: 'Invalid Host header. Bridge accepts loopback hosts only.',
    });
  }
  next();
});

// Poll for new messages (long-poll style)
app.get('/messages', (req, res) => {
  const msgs = messageQueue.splice(0, messageQueue.length);
  if (msgs.length) {
    stats.delivered += msgs.length;
    stats.lastDeliveredAt = new Date().toISOString();
  }
  res.json(msgs);
});

// Send a message
app.post('/send', async (req, res) => {
  if (!sock || connectionState !== 'connected') {
    return res.status(503).json({ error: 'Not connected to WhatsApp' });
  }

  const { chatId, message, replyTo } = req.body;
  if (!chatId || !message) {
    return res.status(400).json({ error: 'chatId and message are required' });
  }

  try {
    const chunks = splitLongMessage(formatOutgoingMessage(message));
    const messageIds = [];
    // Humanise: show "typing…" and add a Gaussian think-delay before the
    // first chunk so replies are never instant.
    await sock.sendPresenceUpdate('composing', chatId).catch(() => {});
    await sleep(gaussianRandom(2200, 700, 1200, 4200));
    for (let i = 0; i < chunks.length; i += 1) {
      const sent = await sendWithTimeout(chatId, { text: chunks[i], linkPreview: null });
      trackSentMessageId(sent);
      if (sent?.key?.id) messageIds.push(sent.key.id);
      if (chunks.length > 1 && i < chunks.length - 1) {
        // Keep "typing…" alive between fragments + Gaussian jitter so
        // multi-part replies read as human typing, not a metronome.
        await sock.sendPresenceUpdate('composing', chatId).catch(() => {});
        await sleep(gaussianRandom(1600, 600, 800, 3500));
      }
    }

    res.json({
      success: true,
      messageId: messageIds[messageIds.length - 1],
      messageIds,
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// Edit a previously sent message
app.post('/edit', async (req, res) => {
  if (!sock || connectionState !== 'connected') {
    return res.status(503).json({ error: 'Not connected to WhatsApp' });
  }

  const { chatId, messageId, message } = req.body;
  if (!chatId || !messageId || !message) {
    return res.status(400).json({ error: 'chatId, messageId, and message are required' });
  }

  try {
    const key = { id: messageId, fromMe: true, remoteJid: chatId };
    const chunks = splitLongMessage(formatOutgoingMessage(message));
    const messageIds = [];

    await sendWithTimeout(chatId, { text: chunks[0], edit: key, linkPreview: null });
    if (chunks.length > 1) {
      for (let i = 1; i < chunks.length; i += 1) {
        const sent = await sendWithTimeout(chatId, { text: chunks[i], linkPreview: null });
        trackSentMessageId(sent);
        if (sent?.key?.id) messageIds.push(sent.key.id);
        if (i < chunks.length - 1) {
          await sleep(CHUNK_DELAY_MS);
        }
      }
    }

    res.json({ success: true, messageIds });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// MIME type map and media type inference for /send-media
const MIME_MAP = {
  jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png',
  webp: 'image/webp', gif: 'image/gif',
  mp4: 'video/mp4', mov: 'video/quicktime', avi: 'video/x-msvideo',
  mkv: 'video/x-matroska', '3gp': 'video/3gpp',
  pdf: 'application/pdf',
  doc: 'application/msword',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
};

function inferMediaType(ext) {
  if (['jpg', 'jpeg', 'png', 'webp', 'gif'].includes(ext)) return 'image';
  if (['mp4', 'mov', 'avi', 'mkv', '3gp'].includes(ext)) return 'video';
  if (['ogg', 'opus', 'mp3', 'wav', 'm4a'].includes(ext)) return 'audio';
  return 'document';
}

// Send media (image, video, document) natively
app.post('/send-media', async (req, res) => {
  if (!sock || connectionState !== 'connected') {
    return res.status(503).json({ error: 'Not connected to WhatsApp' });
  }

  const { chatId, filePath, mediaType, caption, fileName } = req.body;
  if (!chatId || !filePath) {
    return res.status(400).json({ error: 'chatId and filePath are required' });
  }

  try {
    if (!existsSync(filePath)) {
      return res.status(404).json({ error: `File not found: ${filePath}` });
    }

    const buffer = readFileSync(filePath);
    const ext = filePath.toLowerCase().split('.').pop();
    const type = mediaType || inferMediaType(ext);
    let msgPayload;

    switch (type) {
      case 'image':
        msgPayload = { image: buffer, caption: caption || undefined, mimetype: MIME_MAP[ext] || 'image/jpeg' };
        break;
      case 'video':
        msgPayload = { video: buffer, caption: caption || undefined, mimetype: MIME_MAP[ext] || 'video/mp4' };
        break;
      case 'audio': {
        // WhatsApp only renders a native voice bubble (ptt) when the file is ogg/opus.
        // If the caller passes mp3, wav, m4a etc. (e.g. from Edge TTS / NeuTTS),
        // silently convert to ogg/opus via ffmpeg so ptt is always honoured.
        let audioBuffer = buffer;
        let audioExt = ext;
        const needsConversion = !['ogg', 'opus'].includes(ext);
        let tmpPath = null;
        if (needsConversion) {
          tmpPath = path.join(tmpdir(), `alice_voice_${randomBytes(6).toString('hex')}.ogg`);
          try {
            execSync(
              `ffmpeg -y -i ${JSON.stringify(filePath)} -ar 48000 -ac 1 -c:a libopus ${JSON.stringify(tmpPath)}`,
              { timeout: 30000, stdio: 'pipe' }
            );
            audioBuffer = readFileSync(tmpPath);
            audioExt = 'ogg';
          } catch (convErr) {
            // ffmpeg not available or conversion failed — fall back to original format
            console.warn('[bridge] ffmpeg conversion failed, sending as file attachment:', convErr.message);
          } finally {
            try { if (tmpPath && existsSync(tmpPath)) unlinkSync(tmpPath); } catch (_) {}
          }
        }
        const audioMime = (audioExt === 'ogg' || audioExt === 'opus') ? 'audio/ogg; codecs=opus' : 'audio/mpeg';
        msgPayload = { audio: audioBuffer, mimetype: audioMime, ptt: audioExt === 'ogg' || audioExt === 'opus' };
        break;
      }
      case 'document':
      default:
        msgPayload = {
          document: buffer,
          fileName: fileName || path.basename(filePath),
          caption: caption || undefined,
          mimetype: MIME_MAP[ext] || 'application/octet-stream',
        };
        break;
    }

    const sent = await sendWithTimeout(chatId, msgPayload);
    trackSentMessageId(sent);
    res.json({ success: true, messageId: sent?.key?.id });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// Typing indicator
app.post('/typing', async (req, res) => {
  if (!sock || connectionState !== 'connected') {
    return res.status(503).json({ error: 'Not connected' });
  }

  const { chatId } = req.body;
  if (!chatId) return res.status(400).json({ error: 'chatId required' });

  try {
    await sock.sendPresenceUpdate('composing', chatId);
    res.json({ success: true });
  } catch (err) {
    res.json({ success: false });
  }
});

// Chat info
app.get('/chat/:id', async (req, res) => {
  const chatId = req.params.id;
  const isGroup = chatId.endsWith('@g.us');

  if (isGroup && sock) {
    try {
      const metadata = await sock.groupMetadata(chatId);
      return res.json({
        name: metadata.subject,
        isGroup: true,
        participants: metadata.participants.map(p => p.id),
      });
    } catch {
      // Fall through to default
    }
  }

  res.json({
    name: chatId.replace(/@.*/, ''),
    isGroup,
    participants: [],
  });
});

// Health check
app.get('/health', (req, res) => {
  res.json({
    status: connectionState,
    queueLength: messageQueue.length,
    uptime: process.uptime(),
    scriptHash: SCRIPT_HASH,
    // Inbound telemetry: `received` counts upserts, `queued` counts messages
    // that passed every gate, `delivered` counts messages drained by the
    // Python adapter. `received` growing while `delivered` stays flat means
    // messages are being dropped; `droppedReasons` says why.
    stats: { ...stats },
    mode: WHATSAPP_MODE,
    agentGroup: {
      name: AGENT_GROUP_NAME,
      jid: agentGroupJid,
      source: agentGroupSource,
      resolvedAt: agentGroupResolvedAt,
      matches: agentGroupMatches,
    },
    self: {
      id: sock?.user?.id || null,
      lid: sock?.user?.lid || null,
    },
    antiban: sock?.antiban?.getStats() || null,
  });
});

// Start
if (PAIR_ONLY) {
  // Pair-only mode: just connect, show QR, save creds, exit. No HTTP server.
  console.log('📱 WhatsApp pairing mode');
  console.log(`📁 Session: ${SESSION_DIR}`);
  console.log();
  startSocket();
} else {
  app.listen(PORT, '127.0.0.1', () => {
    console.log(`🌉 WhatsApp bridge listening on port ${PORT} (mode: ${WHATSAPP_MODE})`);
    console.log(`📁 Session stored in: ${SESSION_DIR}`);
    if (ALLOWED_USERS.size > 0) {
      console.log(`🔒 Allowed users: ${Array.from(ALLOWED_USERS).join(', ')}`);
    } else if (WHATSAPP_MODE === 'self-chat') {
      console.log(`🔒 Self-chat mode — only your own messages to yourself are processed.`);
    } else {
      console.log(`🔒 No WHATSAPP_ALLOWED_USERS set — incoming messages are rejected.`);
      console.log(`   Set WHATSAPP_ALLOWED_USERS=<phone> to authorize specific users,`);
      console.log(`   or WHATSAPP_ALLOWED_USERS=* for an explicit open bot.`);
    }
    if (WHATSAPP_MODE === 'bot' && FORWARD_OWNER_MESSAGES) {
      console.log(`👤 WHATSAPP_FORWARD_OWNER_MESSAGES=true — owner-typed messages will be forwarded with fromOwner:true`);
    }
    console.log();
    startSocket();
  });
}
