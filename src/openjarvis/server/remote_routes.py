"""Commands from outside the Mac (the iPhone), protected by a token.

``POST /v1/jarvis/remote/command`` with ``Authorization: Bearer <token>``
and ``{"texto": "..."}`` runs the request on the Mac exactly like a spoken
one (instant Mac actions, then the local model with every tool) and returns
the reply as text, for a Siri Shortcut or a future phone bridge to speak.

The token lives in ``~/.openjarvis/remote_token`` and is created with
``jarvis remote token``. Without it the route is off. This route does not
open the server to the network by itself: reaching the Mac from the iPhone
(Tailscale or the local network) is a separate, explicit step.
"""

from __future__ import annotations

import asyncio
import hmac
import secrets
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field


def token_path() -> Path:
    return Path.home() / ".openjarvis" / "remote_token"


def load_token(path: Optional[Path] = None) -> str:
    try:
        return (path or token_path()).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def create_token(path: Optional[Path] = None) -> str:
    """Create (or return the existing) remote token, readable only by the user."""
    path = path or token_path()
    existing = load_token(path)
    if existing:
        return existing
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token + "\n", encoding="utf-8")
    path.chmod(0o600)
    return token


class RemoteCommand(BaseModel):
    texto: str = Field(default="", max_length=2000)
    # Also say the reply on the Mac's speakers.
    falar_no_mac: bool = False


def _check(authorization: Optional[str]) -> None:
    expected = load_token()
    if not expected:
        raise HTTPException(status_code=403, detail="Comandos remotos desligados. Rode: jarvis remote token")
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not given or not hmac.compare_digest(given, expected):
        raise HTTPException(status_code=401, detail="Token inválido.")


def create_remote_router() -> APIRouter:
    router = APIRouter(prefix="/v1/jarvis/remote", tags=["jarvis"])

    @router.post("/command")
    async def remote_command(
        request: Request,
        body: RemoteCommand,
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _check(authorization)
        from openjarvis.server.models import ChatCompletionRequest, ChatMessage
        from openjarvis.server.quick_actions import run_quick_action
        from openjarvis.server.routes import _handle_agent, _quick_action_for

        state = request.app.state
        agent = getattr(state, "agent", None)
        bus = getattr(state, "bus", None)
        import re

        # Siri hands over everything it heard, often with the wake words
        # ("E aí Siri, Jarvis, ..."; "Jarvis" misheard as "Já").
        text = re.sub(
            r"^(?:(?:e\s+a[ií]|ei|ok|ol[aá]|oi|siri|jarvis|j[aá]|charles|cheers|chaves)[\s,.!]+)+",
            "",
            body.texto.strip(),
            flags=re.IGNORECASE,
        ).strip()
        if not text:
            return {"resposta": "Não ouvi nada. Tente de novo."}
        reply = ""
        quick = _quick_action_for(agent, text) if agent is not None else None
        if quick is not None:
            action, tool = quick
            _ok, reply = await asyncio.to_thread(run_quick_action, action, bus, tool)
        elif agent is not None:
            model = getattr(state, "model", "") or ""
            req = ChatCompletionRequest(
                model=model,
                messages=[ChatMessage(role="user", content=text)],
            )
            response = await asyncio.to_thread(
                _handle_agent,
                agent,
                model,
                req,
                None,
                trace_store=getattr(state, "trace_store", None),
                bus=bus,
            )
            reply = response.choices[0].message.content if response.choices else ""
        else:
            raise HTTPException(status_code=503, detail="O agente do JARVIS não está carregado.")

        presence = getattr(state, "jarvis_presence", None)
        if presence is not None:
            presence.report_voice_state("standby", transcript=text, response=reply)
        if body.falar_no_mac and reply:
            from openjarvis.voice.greeting import speak

            port = request.url.port or 8000
            asyncio.get_running_loop().run_in_executor(None, speak, f"http://127.0.0.1:{port}", reply)
        return {"resposta": reply}

    return router


__all__ = ["create_remote_router", "create_token", "load_token", "token_path"]
