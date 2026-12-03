"""Fish Audio voice agent sessions for JARVIS.

The desktop app talks to the user's fish.audio voice agent through the
official Web SDK. Following fish.audio's authenticated-session flow, this
server creates each session with the user's API key (kept on this Mac in
``~/.openjarvis/fish_audio.json``) and hands the session token to the app,
so the key never reaches the web view.

The agent's client tools (opening apps, sites and folders, closing apps,
finding files) run here, through the same Mac tools the local JARVIS uses.

Settings (``~/.openjarvis/fish_audio.json``):
    {"api_key": "...", "agent_id": "...", "agent_enabled": true}
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

SESSIONS_URL = "https://api.fish.audio/v1/agent/sessions"
DEFAULT_AGENT_ID = "4b3005e7a9f648dbacc0d9f95b5f8cc7"
DEFAULT_TIMEZONE = "America/Sao_Paulo"

# Client tools the agent may call, and the local tool that runs each one.
AGENT_TOOLS = {
    "mac_open": "mac_open",
    "mac_close_app": "mac_close_app",
    "mac_find_files": "mac_find_files",
}

# Messages for the app, in Portuguese, by fish.audio status code.
_ERRORS = {
    401: "A chave de API do fish.audio é inválida.",
    402: "A conta do fish.audio está sem créditos de Agent.",
    403: "O fish.audio recusou o acesso a este agente.",
    409: "O agente do fish.audio ainda não foi publicado.",
    422: "O fish.audio recusou os dados da sessão.",
    429: "Todas as linhas do fish.audio estão em uso. Tente de novo em instantes.",
}


def settings_path() -> Path:
    return Path.home() / ".openjarvis" / "fish_audio.json"


def load_agent_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    import os

    data: Dict[str, Any] = {}
    try:
        data = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    api_key = str(os.environ.get("FISH_API_KEY") or data.get("api_key") or "").strip()
    agent_id = str(os.environ.get("FISH_AGENT_ID") or data.get("agent_id") or DEFAULT_AGENT_ID).strip()
    return {
        "api_key": api_key,
        "agent_id": agent_id,
        # The local JARVIS answers by default (all Mac commands, offline);
        # the hosted agent conversation is opt-in.
        "enabled": bool(data.get("agent_enabled", False)),
        "timezone": str(data.get("timezone") or DEFAULT_TIMEZONE),
    }


def public_config(settings: Dict[str, Any]) -> Dict[str, Any]:
    """What the app may know: never the key."""
    return {
        "agent_id": settings["agent_id"],
        "configured": bool(settings["api_key"] and settings["agent_id"]),
        "enabled": settings["enabled"],
    }


class AgentStatus(BaseModel):
    active: bool
    mode: Optional[str] = None
    status: Optional[str] = None
    error: Optional[str] = Field(default=None, max_length=300)
    transcript: Optional[str] = Field(default=None, max_length=2000)
    response: Optional[str] = Field(default=None, max_length=4000)


class AgentRequest(BaseModel):
    text: str = Field(default="", max_length=2000)


class AgentToolCall(BaseModel):
    name: str
    params: Dict[str, Any] = Field(default_factory=dict)


def run_agent_tool(name: str, params: Dict[str, Any], bus=None) -> Dict[str, Any]:
    """Run one of the agent's Mac tools and return a JSON-able result."""
    import time
    import uuid

    from openjarvis.core.events import EventType
    from openjarvis.tools.mac_control import (
        DONE_HINT,
        MacCloseAppTool,
        MacFindFilesTool,
        MacOpenTool,
    )

    classes = {"mac_open": MacOpenTool, "mac_close_app": MacCloseAppTool, "mac_find_files": MacFindFilesTool}
    local = AGENT_TOOLS.get(name)
    if local is None:
        return {"ok": False, "result": f"Ferramenta desconhecida: {name}"}
    tool = classes[local]()
    allowed = tool.spec.parameters.get("properties", {})
    clean = {k: v for k, v in (params or {}).items() if k in allowed}
    call_id = uuid.uuid4().hex[:8]
    if bus is not None:  # lights the SYSTEM connector on the core
        bus.publish(EventType.TOOL_CALL_START, {"tool": local, "call_id": call_id, "arguments": clean})
    started = time.time()
    try:
        result = tool.execute(**clean)
        ok, text = bool(result.success), str(result.content)
    except Exception as exc:
        ok, text = False, f"Falhou: {exc}"
    if bus is not None:
        bus.publish(
            EventType.TOOL_CALL_END,
            {"tool": local, "call_id": call_id, "success": ok, "latency": time.time() - started},
        )
    return {"ok": ok, "result": text.replace(DONE_HINT, "").strip()}


def create_fish_agent_router() -> APIRouter:
    router = APIRouter(prefix="/v1/jarvis/agent", tags=["jarvis"])

    @router.get("/config")
    async def agent_config() -> Dict[str, Any]:
        return public_config(load_agent_settings())

    @router.post("/session")
    async def agent_session() -> Dict[str, Any]:
        import httpx

        settings = load_agent_settings()
        if not settings["api_key"]:
            raise HTTPException(
                status_code=412,
                detail="Configure a chave de API do fish.audio em ~/.openjarvis/fish_audio.json.",
            )
        body = {
            "agent_id": settings["agent_id"],
            "tool_events": True,
            "timezone": settings["timezone"],
            "end_user_id": "jarvis-desktop",
            "metadata": {"app": "jarvis-desktop"},
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    SESSIONS_URL,
                    json=body,
                    headers={"Authorization": f"Bearer {settings['api_key']}"},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Sem conexão com o fish.audio: {exc}") from exc
        if resp.status_code >= 400:
            logger.warning("fish.audio session failed: %s %s", resp.status_code, resp.text[:300])
            raise HTTPException(
                status_code=502 if resp.status_code >= 500 else resp.status_code,
                detail=_ERRORS.get(resp.status_code, f"O fish.audio respondeu {resp.status_code}."),
            )
        # Pass the token through unchanged, as the SDK expects.
        return resp.json()

    @router.post("/tool")
    async def agent_tool(request: Request, call: AgentToolCall) -> Dict[str, Any]:
        bus = getattr(request.app.state, "bus", None)
        return await asyncio.to_thread(run_agent_tool, call.name, call.params, bus)

    @router.post("/request")
    async def agent_request(request: Request, body: Optional[AgentRequest] = None) -> Dict[str, Any]:
        """The wake word was heard: ask the app to open a conversation, with
        what was said after "Jarvis" as its first message."""
        presence = getattr(request.app.state, "jarvis_presence", None)
        if presence is None:
            raise HTTPException(status_code=503, detail="JARVIS presence hub not running")
        presence.request_agent((body.text if body else "").strip())
        return {"ok": True}

    @router.post("/status")
    async def agent_status(request: Request, body: AgentStatus) -> Dict[str, Any]:
        presence = getattr(request.app.state, "jarvis_presence", None)
        if presence is None:
            raise HTTPException(status_code=503, detail="JARVIS presence hub not running")
        presence.report_agent(
            active=body.active,
            mode=body.mode,
            status=body.status,
            error=body.error,
            transcript=body.transcript,
            response=body.response,
        )
        return {"ok": True}

    return router


__all__ = [
    "AGENT_TOOLS",
    "DEFAULT_AGENT_ID",
    "create_fish_agent_router",
    "load_agent_settings",
    "public_config",
    "run_agent_tool",
]
