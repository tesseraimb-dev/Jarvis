"""JARVIS presence hub: real-time assistant state for the Neural Core UI.

The hub subscribes to the server-wide :class:`~openjarvis.core.events.EventBus`
and turns the events every agent run already publishes (turn start/end,
inference, tool calls) into one visual state. The voice service reports the
states only it knows about (listening, speaking) through ``POST
/v1/jarvis/state``. Clients follow the combined state over SSE at
``GET /v1/jarvis/events``.

Nothing here simulates activity: every state change is caused by a real
backend event or by a report from the voice service.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from openjarvis.core.events import Event, EventBus, EventType

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# States
# ---------------------------------------------------------------------------

STANDBY = "standby"
LISTENING = "listening"
THINKING = "thinking"
SEARCHING = "searching"
SPEAKING = "speaking"
ERROR = "error"

VISUAL_STATES = (STANDBY, LISTENING, THINKING, SEARCHING, SPEAKING, ERROR)

# States the voice service may report about itself.
VOICE_STATES = frozenset({STANDBY, LISTENING, THINKING, SPEAKING, ERROR})

# How long a failed tool call keeps the core in ERROR.
_ERROR_HOLD_SECONDS = 4.0
# Activity older than this is considered stale (a crashed run that never
# published its END event must not keep the core busy forever).
_ACTIVITY_TTL_SECONDS = 180.0
# The voice service sends a heartbeat every few seconds.
_VOICE_ONLINE_SECONDS = 12.0
# A voice state report expires if the service stops updating it.
_VOICE_STATE_TTL_SECONDS = 120.0

# ---------------------------------------------------------------------------
# Connectors: one table maps real tools/capabilities to the orbital ring.
# Add a tool to a connector's ``tools`` to light it up when it runs.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConnectorSpec:
    id: str
    label: str
    icon: str
    tools: FrozenSet[str] = field(default_factory=frozenset)
    prefixes: Tuple[str, ...] = ()


JARVIS_CONNECTORS: Tuple[ConnectorSpec, ...] = (
    ConnectorSpec(
        "web_search",
        "WEB SEARCH",
        "globe",
        frozenset({"web_search", "http_request"}),
        ("browser_",),
    ),
    ConnectorSpec(
        "memory",
        "MEMORY",
        "brain",
        frozenset(
            {
                "memory_store",
                "memory_search",
                "memory_retrieve",
                "memory_index",
                "memory_manage",
                "knowledge_search",
                "knowledge_sql",
                "retrieval",
                "scan_chunks",
                "user_profile_manage",
                "record_decision",
            }
        ),
        ("kg_",),
    ),
    ConnectorSpec(
        "files",
        "FILES",
        "folder",
        frozenset({"file_read", "file_write", "apply_patch", "pdf_extract"}),
        ("git_",),
    ),
    ConnectorSpec(
        "ai_engine",
        "AI ENGINE",
        "cpu",
        frozenset({"think", "llm", "calculator", "image_generate"}),
    ),
    ConnectorSpec(
        "voice",
        "VOICE",
        "mic",
        frozenset({"text_to_speech", "audio_transcribe"}),
    ),
    ConnectorSpec(
        "automation",
        "AUTOMATION",
        "workflow",
        frozenset(
            {
                "digest_collect",
                "queue_action",
                "get_pending_actions",
                "execute_pending_actions",
                "skill_manage",
                "channel_send",
                "channel_list",
                "channel_status",
            }
        ),
        ("agent_",),
    ),
    ConnectorSpec(
        "system",
        "SYSTEM",
        "terminal",
        frozenset(
            {
                "shell_exec",
                "docker_shell_exec",
                "mac_open",
                "mac_close_app",
                "mac_find_files",
                "code_interpreter",
                "code_interpreter_docker",
                "repl",
                "db_query",
                "check_permission",
            }
        ),
    ),
    ConnectorSpec("connectors", "CONNECTORS", "plug", frozenset()),
)

# Tool calls that mean "looking information up" rather than generic work.
SEARCH_TOOLS: FrozenSet[str] = frozenset(
    {
        "web_search",
        "http_request",
        "knowledge_search",
        "knowledge_sql",
        "memory_search",
        "memory_retrieve",
        "retrieval",
        "scan_chunks",
        "kg_query",
        "kg_neighbors",
        "browser_navigate",
        "browser_extract",
    }
)


def connector_for_tool(tool: str) -> Optional[str]:
    """Return the id of the orbital connector a tool belongs to, if any."""
    name = (tool or "").strip()
    if not name:
        return None
    for spec in JARVIS_CONNECTORS:
        if name in spec.tools:
            return spec.id
    for spec in JARVIS_CONNECTORS:
        if any(name.startswith(prefix) for prefix in spec.prefixes):
            return spec.id
    # MCP / third-party tools: they reach outside the core.
    return "connectors"


# ---------------------------------------------------------------------------
# Voice configuration (persisted, user-controlled)
# ---------------------------------------------------------------------------

_DEFAULT_VOICE_CONFIG: Dict[str, Any] = {
    "listening_enabled": True,
    "sensitivity": 0.5,
    "speak_replies": True,
}


def voice_config_path() -> Path:
    from openjarvis.core.config import DEFAULT_CONFIG_DIR

    return Path(DEFAULT_CONFIG_DIR) / "jarvis_voice.json"


def load_voice_config(path: Optional[Path] = None) -> Dict[str, Any]:
    target = path or voice_config_path()
    data = dict(_DEFAULT_VOICE_CONFIG)
    try:
        stored = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if isinstance(stored, dict):
        for key, default in _DEFAULT_VOICE_CONFIG.items():
            value = stored.get(key, default)
            if isinstance(default, bool):
                data[key] = bool(value)
            elif isinstance(default, float):
                try:
                    data[key] = min(1.0, max(0.0, float(value)))
                except (TypeError, ValueError):
                    data[key] = default
    return data


def save_voice_config(values: Dict[str, Any], path: Optional[Path] = None) -> None:
    target = path or voice_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(values, indent=2), encoding="utf-8")
    os.replace(tmp, target)


# ---------------------------------------------------------------------------
# Presence hub
# ---------------------------------------------------------------------------


class JarvisPresence:
    """Thread-safe aggregation of real backend activity into one state."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._clock = clock
        self._wall = wall_clock
        self._lock = threading.Lock()
        self._turns: List[float] = []
        self._inferences: List[float] = []
        self._tools: Dict[str, List[float]] = {}
        self._connector_last: Dict[str, float] = {}
        self._error: Optional[Tuple[str, float]] = None
        self._voice_state: Optional[Tuple[str, float]] = None
        self._voice_heartbeat: Optional[float] = None
        self._voice_info: Dict[str, Any] = {}
        self._last_transcript: str = ""
        self._last_response: str = ""
        self._speech: Optional[Dict[str, Any]] = None
        # fish.audio voice agent conversation, reported by the app.
        self._agent: Dict[str, Any] = {
            "active": False,
            "mode": None,
            "status": None,
            "error": None,
            "requests": 0,
            "first_message": "",
        }
        self._agent_since = 0.0
        self._seq = 0
        self._subscribers: Set[Tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
        self._bus: Optional[EventBus] = None
        self._callbacks: Dict[EventType, Callable[[Event], None]] = {}

    # -- event bus ---------------------------------------------------------

    def attach(self, bus: Optional[EventBus]) -> None:
        if bus is None or self._bus is bus:
            return
        self._bus = bus
        handlers = {
            EventType.AGENT_TURN_START: self._on_turn_start,
            EventType.AGENT_TURN_END: self._on_turn_end,
            EventType.INFERENCE_START: self._on_inference_start,
            EventType.INFERENCE_END: self._on_inference_end,
            EventType.TOOL_CALL_START: self._on_tool_start,
            EventType.TOOL_CALL_END: self._on_tool_end,
            EventType.TOOL_TIMEOUT: self._on_tool_timeout,
        }
        for event_type, handler in handlers.items():
            bus.subscribe(event_type, handler)
            self._callbacks[event_type] = handler

    def detach(self) -> None:
        if self._bus is None:
            return
        for event_type, handler in self._callbacks.items():
            self._bus.unsubscribe(event_type, handler)
        self._callbacks.clear()
        self._bus = None

    def _on_turn_start(self, event: Event) -> None:
        with self._lock:
            self._turns.append(self._clock())
        self._changed()

    def _on_turn_end(self, event: Event) -> None:
        with self._lock:
            if self._turns:
                self._turns.pop(0)
        self._changed()

    def _on_inference_start(self, event: Event) -> None:
        with self._lock:
            self._inferences.append(self._clock())
        self._changed()

    def _on_inference_end(self, event: Event) -> None:
        with self._lock:
            if self._inferences:
                self._inferences.pop(0)
        self._changed()

    def _on_tool_start(self, event: Event) -> None:
        tool = str((event.data or {}).get("tool") or "")
        now = self._clock()
        with self._lock:
            self._tools.setdefault(tool, []).append(now)
            connector = connector_for_tool(tool)
            if connector:
                self._connector_last[connector] = now
        self._changed()

    def _on_tool_end(self, event: Event) -> None:
        data = event.data or {}
        tool = str(data.get("tool") or "")
        now = self._clock()
        with self._lock:
            started = self._tools.get(tool)
            if started:
                started.pop(0)
                if not started:
                    self._tools.pop(tool, None)
            connector = connector_for_tool(tool)
            if connector:
                self._connector_last[connector] = now
            if data.get("success") is False:
                self._error = (f"Falha na ferramenta {tool}", now)
        self._changed()

    def _on_tool_timeout(self, event: Event) -> None:
        tool = str((event.data or {}).get("tool") or "")
        with self._lock:
            self._error = (f"Tempo esgotado na ferramenta {tool}", self._clock())
        self._changed()

    # -- voice service reports ----------------------------------------------

    def report_voice_state(
        self,
        state: str,
        *,
        transcript: Optional[str] = None,
        response: Optional[str] = None,
        message: Optional[str] = None,
        envelope: Optional[List[float]] = None,
        envelope_interval_ms: int = 50,
    ) -> None:
        if state not in VOICE_STATES:
            raise ValueError(f"Unknown voice state: {state}")
        now = self._clock()
        with self._lock:
            self._voice_state = (state, now)
            self._voice_heartbeat = now
            if transcript is not None:
                self._last_transcript = transcript[:2000]
            if response is not None:
                self._last_response = response[:4000]
            if state == ERROR:
                self._error = (message or "Erro no serviço de voz", now)
            if state == SPEAKING and envelope:
                self._speech = {
                    "envelope": [
                        round(min(1.0, max(0.0, float(v))), 3) for v in envelope[:6000]
                    ],
                    "interval_ms": max(10, int(envelope_interval_ms)),
                    "started_at": self._wall(),
                }
            elif state != SPEAKING:
                self._speech = None
        self._changed()

    def request_agent(self, first_message: str = "") -> None:
        """Ask the app to open a conversation with the voice agent."""
        with self._lock:
            self._agent["requests"] += 1
            self._agent["first_message"] = first_message[:2000]
        self._changed()

    def report_agent(
        self,
        *,
        active: bool,
        mode: Optional[str] = None,
        status: Optional[str] = None,
        error: Optional[str] = None,
        transcript: Optional[str] = None,
        response: Optional[str] = None,
    ) -> None:
        now = self._clock()
        with self._lock:
            if status != self._agent.get("status") or active != self._agent.get("active"):
                self._agent_since = now
            self._agent.update(
                {
                    "active": bool(active),
                    "mode": mode if active else None,
                    "status": status,
                    "error": error,
                }
            )
            if transcript is not None:
                self._last_transcript = transcript[:2000]
            if response is not None:
                self._last_response = response[:4000]
            if error:
                self._error = (error, now)
        self._changed()

    def _agent_live(self, now: float) -> bool:
        """Active, unless stuck connecting (e.g. waiting for a permission):
        then the local listener takes over again after a while."""
        if not self._agent["active"]:
            return False
        if self._agent.get("status") == "connecting" and now - self._agent_since > _AGENT_CONNECT_SECONDS:
            return False
        return True

    @property
    def agent_active(self) -> bool:
        with self._lock:
            return self._agent_live(self._clock())

    def voice_heartbeat(self, info: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            self._voice_heartbeat = self._clock()
            if info:
                self._voice_info = {
                    k: v for k, v in info.items() if k in _VOICE_INFO_KEYS
                }
        self._changed()

    # -- derived state -------------------------------------------------------

    def _prune(self, now: float) -> None:
        cutoff = now - _ACTIVITY_TTL_SECONDS
        self._turns = [t for t in self._turns if t >= cutoff]
        self._inferences = [t for t in self._inferences if t >= cutoff]
        for tool in list(self._tools):
            kept = [t for t in self._tools[tool] if t >= cutoff]
            if kept:
                self._tools[tool] = kept
            else:
                self._tools.pop(tool, None)
        if self._error and now - self._error[1] > _ERROR_HOLD_SECONDS:
            self._error = None
        if self._voice_state and now - self._voice_state[1] > _VOICE_STATE_TTL_SECONDS:
            self._voice_state = None

    def _voice_online(self, now: float) -> bool:
        return (
            self._voice_heartbeat is not None
            and now - self._voice_heartbeat <= _VOICE_ONLINE_SECONDS
        )

    def _state(self, now: float) -> str:
        if self._agent_live(now):
            mode = self._agent.get("mode")
            if mode == SPEAKING:
                return SPEAKING
            if mode == THINKING:
                return THINKING
            return LISTENING
        voice = self._voice_state[0] if self._voice_state else None
        if voice == SPEAKING:
            return SPEAKING
        if voice == LISTENING:
            return LISTENING
        if self._error:
            return ERROR
        if any(
            tool in SEARCH_TOOLS or tool.startswith("browser_") for tool in self._tools
        ):
            return SEARCHING
        if self._turns or self._inferences or self._tools or voice == THINKING:
            return THINKING
        return STANDBY

    def snapshot(self) -> Dict[str, Any]:
        now = self._clock()
        with self._lock:
            self._prune(now)
            active_tools = sorted(self._tools)
            active_connectors = sorted(
                {c for c in (connector_for_tool(t) for t in active_tools) if c}
            )
            recent_connectors = sorted(
                cid for cid, ts in self._connector_last.items() if now - ts <= 6.0
            )
            voice_online = self._voice_online(now)
            return {
                "seq": self._seq,
                "state": self._state(now),
                "active_tools": active_tools,
                "active_connectors": active_connectors,
                "recent_connectors": recent_connectors,
                "error": self._error[0] if self._error else None,
                "voice": {
                    "online": voice_online,
                    "state": self._voice_state[0] if self._voice_state else None,
                    "info": dict(self._voice_info) if voice_online else {},
                },
                "transcript": self._last_transcript,
                "response": self._last_response,
                "speech": dict(self._speech) if self._speech else None,
                "agent": {**self._agent, "active": self._agent_live(now)},
                "server_time": self._wall(),
            }

    @property
    def voice_online(self) -> bool:
        with self._lock:
            return self._voice_online(self._clock())

    # -- subscribers ---------------------------------------------------------

    def subscribe(self) -> asyncio.Queue:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=64)
        with self._lock:
            self._subscribers.add((loop, queue))
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = {
                entry for entry in self._subscribers if entry[1] is not queue
            }

    def _changed(self) -> None:
        with self._lock:
            self._seq += 1
            subscribers = list(self._subscribers)
        if not subscribers:
            return
        snapshot = self.snapshot()
        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(_offer, queue, snapshot)
            except RuntimeError:
                # Loop closed: the client is gone.
                self.unsubscribe(queue)


# A conversation stuck "connecting" this long no longer silences the
# local listener (it is usually waiting for a permission prompt).
_AGENT_CONNECT_SECONDS = 45.0

_VOICE_INFO_KEYS = frozenset(
    {"listening", "muted", "wake_word", "stt_model", "device", "detail", "pid"}
)


def _offer(queue: asyncio.Queue, item: Dict[str, Any]) -> None:
    """Queue the newest snapshot, dropping the oldest when a client lags."""
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    queue.put_nowait(item)


# ---------------------------------------------------------------------------
# Capability (connector availability) report
# ---------------------------------------------------------------------------

_CONNECTED_CACHE: Dict[str, Any] = {"at": 0.0, "value": None}
_CONNECTED_TTL_SECONDS = 30.0


def served_tool_names(app_state: Any) -> List[str]:
    """Names of the tools the served agent can actually call."""
    agent = getattr(app_state, "agent", None)
    executor = getattr(agent, "_executor", None)
    tools = getattr(executor, "_tools", None)
    if isinstance(tools, dict) and tools:
        return sorted(str(name) for name in tools)
    config = getattr(app_state, "config", None)
    enabled = getattr(getattr(config, "tools", None), "enabled", "") or ""
    if isinstance(enabled, (list, tuple)):
        return sorted(str(n).strip() for n in enabled if str(n).strip())
    return sorted(n.strip() for n in str(enabled).split(",") if n.strip())


def _connected_data_sources() -> List[str]:
    now = time.monotonic()
    cached = _CONNECTED_CACHE["value"]
    if cached is not None and now - _CONNECTED_CACHE["at"] < _CONNECTED_TTL_SECONDS:
        return list(cached)
    connected: List[str] = []
    try:
        from openjarvis.core.registry import ConnectorRegistry
        from openjarvis.server import connectors_router as cr

        cr._ensure_connectors_registered()
        for connector_id, cls in ConnectorRegistry.items():
            try:
                inst = cr._instances.get(connector_id) or cls()
                if inst.is_connected():
                    connected.append(connector_id)
            except Exception:  # noqa: BLE001 - a broken connector is just "off"
                continue
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not list data connectors: %s", exc)
    _CONNECTED_CACHE.update(at=now, value=connected)
    return connected


def build_capabilities(
    app_state: Any, presence: JarvisPresence
) -> List[Dict[str, Any]]:
    """Report each orbital connector with its real availability."""
    tools = served_tool_names(app_state)
    tool_set = set(tools)
    config = getattr(app_state, "config", None)

    def tools_for(spec: ConnectorSpec) -> List[str]:
        return sorted(t for t in tool_set if connector_for_tool(t) == spec.id)

    model = getattr(app_state, "model", "") or ""
    engine_name = getattr(app_state, "engine_name", "") or ""
    speech_backend = getattr(app_state, "speech_backend", None)
    memory_backend = getattr(app_state, "memory_backend", None)
    agent_manager = getattr(app_state, "agent_manager", None)
    data_sources = _connected_data_sources()
    voice_online = presence.voice_online

    results: List[Dict[str, Any]] = []
    for spec in JARVIS_CONNECTORS:
        own = tools_for(spec)
        available = bool(own)
        detail = ", ".join(own)
        if spec.id == "ai_engine":
            available = bool(model)
            detail = f"{engine_name or 'motor'} · {model}" if model else "Nenhum modelo"
        elif spec.id == "memory":
            available = bool(own) or memory_backend is not None
            if memory_backend is not None and not own:
                detail = "Memória local"
        elif spec.id == "voice":
            stt = speech_backend is not None
            available = stt or voice_online or bool(own)
            parts = []
            if stt:
                parts.append("voz para texto")
            if voice_online:
                parts.append("escuta ativa")
            parts.extend(own)
            detail = ", ".join(parts) or "Sem mecanismo de voz"
        elif spec.id == "automation":
            enabled = bool(
                getattr(getattr(config, "agent_manager", None), "enabled", False)
            )
            available = bool(own) or agent_manager is not None or enabled
            if not own and (agent_manager is not None or enabled):
                detail = "Gerenciador de agentes"
        elif spec.id == "connectors":
            available = bool(data_sources) or bool(own)
            detail = ", ".join(data_sources + own) or "Nenhuma fonte conectada"
        results.append(
            {
                "id": spec.id,
                "label": spec.label,
                "icon": spec.icon,
                "available": available,
                "detail": detail,
                "tools": own,
            }
        )
    return results


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


class VoiceStateReport(BaseModel):
    state: str
    transcript: Optional[str] = None
    response: Optional[str] = None
    message: Optional[str] = None
    envelope: Optional[List[float]] = Field(default=None, max_length=6000)
    envelope_interval_ms: int = 50


class VoiceHeartbeat(BaseModel):
    listening: bool = False
    muted: bool = False
    wake_word: str = "jarvis"
    stt_model: str = ""
    device: str = ""
    detail: str = ""
    pid: int = 0


class VoiceConfigUpdate(BaseModel):
    listening_enabled: Optional[bool] = None
    sensitivity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    speak_replies: Optional[bool] = None


def _presence(request: Request) -> JarvisPresence:
    presence = getattr(request.app.state, "jarvis_presence", None)
    if presence is None:
        raise HTTPException(status_code=503, detail="JARVIS presence hub not running")
    return presence


def create_jarvis_router() -> APIRouter:
    router = APIRouter(prefix="/v1/jarvis", tags=["jarvis"])

    @router.get("/status")
    async def jarvis_status(request: Request) -> Dict[str, Any]:
        presence = _presence(request)
        capabilities = await asyncio.to_thread(
            build_capabilities, request.app.state, presence
        )
        return {
            "presence": presence.snapshot(),
            "connectors": capabilities,
            "model": getattr(request.app.state, "model", ""),
            "engine": getattr(request.app.state, "engine_name", ""),
            "voice_config": load_voice_config(),
        }

    @router.get("/events")
    async def jarvis_events(request: Request) -> StreamingResponse:
        presence = _presence(request)
        queue = presence.subscribe()

        async def _stream():
            try:
                yield f"event: presence\ndata: {json.dumps(presence.snapshot())}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield f"event: presence\ndata: {json.dumps(item)}\n\n"
            finally:
                presence.unsubscribe(queue)

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/state")
    async def jarvis_report_state(
        request: Request, body: VoiceStateReport
    ) -> Dict[str, Any]:
        presence = _presence(request)
        try:
            presence.report_voice_state(
                body.state,
                transcript=body.transcript,
                response=body.response,
                message=body.message,
                envelope=body.envelope,
                envelope_interval_ms=body.envelope_interval_ms,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "state": presence.snapshot()["state"]}

    @router.post("/voice/heartbeat")
    async def jarvis_voice_heartbeat(
        request: Request, body: VoiceHeartbeat
    ) -> Dict[str, Any]:
        presence = _presence(request)
        presence.voice_heartbeat(body.model_dump())
        from openjarvis.server.fish_agent import load_agent_settings, public_config

        agent = public_config(load_agent_settings())
        return {
            "config": load_voice_config(),
            # The voice service hands "Jarvis" to the fish.audio agent when it
            # is set up, and stays quiet while a conversation is open.
            "agent_mode": agent["configured"] and agent["enabled"],
            "agent_active": presence.agent_active,
        }

    @router.get("/voice/config")
    async def jarvis_voice_config() -> Dict[str, Any]:
        return load_voice_config()

    @router.put("/voice/config")
    async def jarvis_update_voice_config(
        request: Request, body: VoiceConfigUpdate
    ) -> Dict[str, Any]:
        current = load_voice_config()
        for key, value in body.model_dump(exclude_none=True).items():
            current[key] = value
        save_voice_config(current)
        presence = getattr(request.app.state, "jarvis_presence", None)
        if presence is not None:
            presence._changed()
        return current

    return router


__all__ = [
    "JARVIS_CONNECTORS",
    "JarvisPresence",
    "SEARCH_TOOLS",
    "VISUAL_STATES",
    "build_capabilities",
    "connector_for_tool",
    "create_jarvis_router",
    "load_voice_config",
    "save_voice_config",
]
