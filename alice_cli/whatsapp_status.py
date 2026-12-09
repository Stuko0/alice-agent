"""Runtime diagnostics for the WhatsApp Baileys bridge.

``alice whatsapp status`` answers the question the gateway used to answer
wrongly: "is WhatsApp actually able to receive messages right now?"  It
checks the bridge's live ``/health`` payload (connection state, queue,
reconnect count, per-reason drop counters and the resolved agent group) and
cross-checks the configured group allowlist, so a recreated group or a
silent intake drop is visible without reading ``bridge.log`` by hand.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_BRIDGE_PORT = 3000


def _bridge_port() -> int:
    raw = os.getenv("WHATSAPP_BRIDGE_PORT", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    try:
        from alice_cli.config import load_config

        cfg = load_config()
        section = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
        candidate = section.get("bridge_port") if isinstance(section, dict) else None
        if candidate is not None:
            return int(candidate)
    except Exception:
        pass
    return DEFAULT_BRIDGE_PORT


def _fetch_health(port: int, timeout: float = 3.0) -> Optional[Dict[str, Any]]:
    url = f"http://127.0.0.1:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (loopback only)
            if resp.status != 200:
                return None
            payload = resp.read().decode("utf-8", "replace")
        data = json.loads(payload)
        return data if isinstance(data, dict) else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _gateway_platform_state() -> Dict[str, Any]:
    try:
        from alice_constants import get_alice_home

        path = Path(get_alice_home()) / "gateway_state.json"
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        platforms = data.get("platforms") if isinstance(data, dict) else {}
        state = platforms.get("whatsapp") if isinstance(platforms, dict) else None
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def _configured_group_allowlist() -> list[str]:
    try:
        from alice_cli.config import load_config

        cfg = load_config()
        section = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
        raw = section.get("group_allow_from") if isinstance(section, dict) else None
        if raw is None:
            raw = os.getenv("WHATSAPP_GROUP_ALLOWED_USERS") or ""
        if isinstance(raw, (list, tuple)):
            return [str(v).strip() for v in raw if str(v).strip()]
        return [part.strip() for part in str(raw).split(",") if part.strip()]
    except Exception:
        return []


def collect_status() -> Dict[str, Any]:
    port = _bridge_port()
    health = _fetch_health(port)
    allowlist = _configured_group_allowlist()
    agent_group = (health or {}).get("agentGroup") or {}
    group_jid = str(agent_group.get("jid") or "")
    group_source = str(agent_group.get("source") or "none")
    gateway = _gateway_platform_state()

    warnings: list[str] = []
    if health is None:
        warnings.append(
            f"El bridge no responde en 127.0.0.1:{port}. "
            "Arranque el gateway (`alice gateway`) o revise bridge.log."
        )
    else:
        if health.get("status") != "connected":
            warnings.append(
                f"El bridge reporta status={health.get('status')!r}; "
                "no puede recibir mensajes hasta reconectar."
            )
        stats = health.get("stats") or {}
        queued = int(stats.get("queued") or 0)
        delivered = int(stats.get("delivered") or 0)
        queue_len = int(health.get("queueLength") or 0)
        # `received` counts every upsert, including strangers in self-chat
        # mode, so received > delivered is normal on a busy account. Only a
        # queued-but-undelivered message or a routing-shaped drop is a fault.
        if queued > delivered or queue_len > 0:
            warnings.append(
                "El bridge tiene mensajes encolados sin entregar "
                f"(encolados={queued}, entregados={delivered}, cola={queue_len})."
            )
        # Use the relevant-only counters: strangers in self-chat mode are
        # dropped by design and must not raise an alert.
        dropped = stats.get("droppedRelevantReasons") or {}
        suspicious = {
            key: value
            for key, value in dropped.items()
            if key in {
                "no_message",
                "group_not_agent_group",
                "queue_overflow",
                "self_chat_not_self",
                "empty",
            }
        }
        if suspicious:
            detail = ", ".join(f"{k}={v}" for k, v in sorted(suspicious.items()))
            warnings.append(
                "El bridge descartó mensajes que podían ser para Alice "
                f"(recibidos={stats.get('received')}; descartes: {detail})."
            )
        if not group_jid:
            warnings.append(
                "No hay grupo agente resuelto: los mensajes en el grupo se descartan. "
                "Revise WHATSAPP_AGENT_GROUP / WHATSAPP_AGENT_GROUP_JID."
            )
        elif allowlist and "*" not in allowlist and group_jid not in allowlist:
            warnings.append(
                f"El grupo agente resuelto ({group_jid}) no está en group_allow_from "
                f"({', '.join(allowlist)}). El gateway descartará sus mensajes."
            )
        if group_source == "config-jid-unverified":
            warnings.append(
                f"El JID configurado {group_jid} no aparece en los grupos actuales; "
                "puede haber sido recreado."
            )
        if int(stats.get("reconnects") or 0) > 50:
            warnings.append(
                f"Reconexiones acumuladas={stats.get('reconnects')}: "
                "revise bridge.log por tormentas de reconexión."
            )

    if gateway and gateway.get("state") and gateway.get("state") != "connected":
        warnings.append(
            f"gateway_state.json reporta whatsapp={gateway.get('state')} "
            f"({gateway.get('error_message') or 'sin detalle'})."
        )

    return {
        "port": port,
        "health": health,
        "gateway": gateway,
        "configured_group_allowlist": allowlist,
        "warnings": warnings,
    }


def format_status(status: Dict[str, Any]) -> str:
    health = status.get("health")
    lines: list[str] = []
    lines.append("WhatsApp (Baileys)")
    lines.append("=" * 18)
    if not health:
        lines.append(f"Bridge:      sin respuesta en 127.0.0.1:{status['port']}")
    else:
        stats = health.get("stats") or {}
        agent = health.get("agentGroup") or {}
        lines.append(f"Bridge:      {health.get('status')}  ({status['port']})")
        lines.append(f"Modo:        {health.get('mode')}")
        lines.append(
            f"Grupo:       {agent.get('jid') or 'no resuelto'} "
            f"(fuente={agent.get('source')})"
        )
        lines.append(f"Cola:        {health.get('queueLength', 0)}")
        lines.append(
            f"Recibidos:   {stats.get('received', 0)}  "
            f"encolados={stats.get('queued', 0)}  "
            f"entregados={stats.get('delivered', 0)}  "
            f"descartados={stats.get('dropped', 0)}"
        )
        lines.append(
            f"Reconexiones:{stats.get('reconnects', 0)}  "
            f"último motivo={stats.get('lastDisconnectReason')}"
        )
        last_received = stats.get("lastReceivedAt") or stats.get("lastInboundAt")
        lines.append(
            f"Último recibido: {last_received or 'nunca'}  "
            f"encolado: {stats.get('lastQueuedAt') or 'nunca'}"
        )
        drops = stats.get("droppedReasons") or {}
        if drops:
            detail = ", ".join(f"{k}={v}" for k, v in sorted(drops.items()))
            lines.append(f"Descartes:   {detail}")
        relevant = stats.get("droppedRelevantReasons") or {}
        if relevant:
            detail = ", ".join(f"{k}={v}" for k, v in sorted(relevant.items()))
            lines.append(f"Relevantes:  {detail}")
    gateway = status.get("gateway") or {}
    if gateway:
        lines.append(
            f"Gateway:     {gateway.get('state')} "
            f"(actualizado {gateway.get('updated_at') or '?'})"
        )
    allowlist = status.get("configured_group_allowlist") or []
    lines.append(f"Allowlist:   {', '.join(allowlist) if allowlist else '(vacía)'}")
    warnings = status.get("warnings") or []
    if warnings:
        lines.append("")
        lines.append("Avisos:")
        lines.extend(f"  - {w}" for w in warnings)
    return "\n".join(lines)


def cmd_whatsapp_status(args) -> int:
    status = collect_status()
    if getattr(args, "json", False):
        print(json.dumps(status, indent=2, ensure_ascii=False))
    else:
        print(format_status(status))
    healthy = bool(status.get("health")) and status["health"].get("status") == "connected"
    return 0 if healthy else 1


__all__ = ["collect_status", "format_status", "cmd_whatsapp_status"]
