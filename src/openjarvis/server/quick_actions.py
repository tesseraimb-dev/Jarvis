"""Instant macOS actions for short, unambiguous requests.

"Abra o navegador" or "feche a Calculadora" do not need the language model:
running them directly answers at once and can never claim an action that did
not happen. Anything longer or compound ("abra o relatório e me resuma") still
goes to the agent.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional

_OPEN = r"abr[aeio]|abrir|abre|inici[ae]|iniciar|lanc[ae]|execut[ae]|mostr[ae]|entr[ae] n[oa]|v[aá] para|acess[ae]|open"
_CLOSE = r"fech[aeo]|fechei|fechar|encerr[ae]|encerrar|sa[ií]a d[oa]|quit|close"
_PREFIX = r"^(?:(?:ok|ei|e a[ií]|oi)\s*,?\s*)?(?:jarvis\s*[,.!]?\s*)?(?:(?:por favor|pfv|pode|voc[eê] pode|consegue)\s*,?\s*)?"
_SUFFIX = r"\s*(?:,?\s*(?:por favor|pfv|agora|pra mim|para mim))?\s*[.!?]*$"

_OPEN_RE = re.compile(_PREFIX + rf"(?:{_OPEN})\s+(?P<target>.+?)" + _SUFFIX, re.IGNORECASE)
_CLOSE_RE = re.compile(_PREFIX + rf"(?:{_CLOSE})\s+(?P<target>.+?)" + _SUFFIX, re.IGNORECASE)

_CONFIRM_TAIL = re.compile(
    r"\s*,?\s*e\s+(?:depois\s+|ent[aã]o\s+)?(?:me\s+)?(?:avis[ae]|di[gz][ae]?|confirm[ae]|fal[ae])"
    r"(?:\s+(?:quando|se|o que|que)\b.*)?\s*[.!?]*$",
    re.IGNORECASE,
)

# Requests that need understanding, not a single action.
_COMPLEX = re.compile(
    r"\b(e (?:me|depois|ent[aã]o|tamb[eé]m|resum|l[eê]|escrev|envi|mand|procur|pesquis)|resum|traduz|explic|"
    r"envi[ae]|mand[ae]|escrev|cri[ae]|apag|delet|mov[ae]|renome|pesquis|busc|qual|quais|quanto|como|por que|porque)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QuickAction:
    tool: str
    params: Dict[str, Any]


def match_quick_action(text: str) -> Optional[QuickAction]:
    """The direct action for ``text``, or None when the agent should answer."""
    # Drop a trailing instruction block such as the voice service's
    # "[Pedido feito por voz ...]" hint.
    text = re.split(r"\n\s*\n\s*\[", text or "", maxsplit=1)[0].strip()
    # "... e me avise quando abrir" / "... e depois me diga o que fez" only ask
    # for the confirmation the quick reply already gives.
    text = _CONFIRM_TAIL.sub("", text).strip()
    if not text or len(text) > 120 or "\n" in text or _COMPLEX.search(text):
        return None
    candidates = [text]
    # The wake word is often misheard ("Cheers, abro navegador"): also try
    # without a single leading word followed by a comma.
    lead = re.match(r"^[^\s,]{2,12}\s*,\s*(?P<rest>.+)$", text)
    if lead:
        candidates.append(lead.group("rest"))
    for regex, tool, key in ((_CLOSE_RE, "mac_close_app", "app"), (_OPEN_RE, "mac_open", "target")):
        m = next((r for r in (regex.match(c) for c in candidates) if r), None)
        if not m:
            continue
        target = m.group("target").strip(" ,.;:")
        if not target or len(target.split()) > 6 or re.search(r"\s(e|ou)\s", target, re.IGNORECASE):
            return None
        return QuickAction(tool=tool, params={key: target})
    return None


def run_quick_action(action: QuickAction, bus=None, tool=None) -> tuple[bool, str]:
    """Run ``action`` with ``tool`` (the agent's instance) and return
    (success, reply in pt-BR)."""
    from openjarvis.core.events import EventType

    if tool is None:
        from openjarvis.core.registry import ToolRegistry

        tool = ToolRegistry.get(action.tool)()
    call_id = uuid.uuid4().hex[:8]
    if bus is not None:
        bus.publish(
            EventType.TOOL_CALL_START,
            {"tool": action.tool, "call_id": call_id, "arguments": action.params},
        )
    started = time.time()
    try:
        result = tool.execute(**action.params)
        ok, content = bool(result.success), str(result.content)
    except Exception as exc:  # report, never claim success
        ok, content = False, f"Não consegui executar: {exc}"
    if bus is not None:
        bus.publish(
            EventType.TOOL_CALL_END,
            {
                "tool": action.tool,
                "call_id": call_id,
                "success": ok,
                "latency": time.time() - started,
            },
        )
    return ok, reply_for(action, ok, content)


def reply_for(action: QuickAction, ok: bool, content: str) -> str:
    """A short pt-BR reply that repeats what the user asked for."""
    if not ok:
        return content
    from openjarvis.tools.mac_control import DONE_HINT

    first = content.replace(DONE_HINT, "").splitlines()[0]
    spoken = str(next(iter(action.params.values()), "")).strip()
    if action.tool == "mac_close_app":
        if first.endswith("já estava fechado."):
            return first
        return f"Pronto, fechei {spoken}." if spoken else "Pronto, fechei."
    if first.startswith("Documento aberto:"):
        return f"Pronto, abri o documento {first.split(':', 1)[1].strip().rsplit('/', 1)[-1]}."
    return f"Pronto, abri {spoken}." if spoken else "Pronto."


_CLAIM = re.compile(
    r"\b(abri|abert[oa]s?|fechei|fechad[oa]s?|iniciei|executei|encerrei)\b",
    re.IGNORECASE,
)
_ACTION_TOOLS = frozenset({"mac_open", "mac_close_app", "shell_exec"})
HONEST_FALLBACK = (
    "Não consegui confirmar que essa ação foi feita. Tente de forma direta, "
    "por exemplo: \"abra a pasta Downloads\"."
)


def guard_unperformed_claim(reply: str, tool_results) -> str:
    """Replace a reply that claims an action no tool performed in this turn."""
    if not reply or not _CLAIM.search(reply):
        return reply
    for result in tool_results or []:
        if getattr(result, "tool_name", "") in _ACTION_TOOLS and getattr(result, "success", False):
            return reply
    return HONEST_FALLBACK


__all__ = [
    "guard_unperformed_claim","QuickAction", "match_quick_action", "reply_for", "run_quick_action"]
