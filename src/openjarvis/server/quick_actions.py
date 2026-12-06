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


_LEAD = r"^(?:(?:ok|ei|oi|jarvis|pode|por favor|voc[eê] pode|consegue)[\s,.!]+)*"
_MEDIA = [
    (re.compile(_LEAD + r"(pausa|pause|pausar|para|parar)\s+(a\s+)?m[uú]sica\b", re.I), {"action": "musica", "comando": "pausar"}),
    (re.compile(_LEAD + r"(toca|tocar|play|continua|continuar|solta)\s+(a\s+)?m[uú]sica\b", re.I), {"action": "musica", "comando": "tocar"}),
    (re.compile(_LEAD + r"((pr[oó]xima|passa|pula)(\s+(a\s+)?(m[uú]sica|faixa))?)\s*[.!]?$", re.I), {"action": "musica", "comando": "próxima"}),
    (re.compile(_LEAD + r"(m[uú]sica anterior|volta\s+(a\s+)?m[uú]sica)\b", re.I), {"action": "musica", "comando": "anterior"}),
    (re.compile(_LEAD + r"(aumenta|aumentar|sobe|subir)\s+(o\s+)?(volume|som)\b", re.I), {"action": "volume", "nivel": "aumentar"}),
    (re.compile(_LEAD + r"(diminui|diminuir|abaixa|abaixar|baixa)\s+(o\s+)?(volume|som)\b", re.I), {"action": "volume", "nivel": "diminuir"}),
    (re.compile(_LEAD + r"(muta|mutar|silencia|silenciar)\b|" + _LEAD + r"(coloca\s+)?(no\s+)?mudo\s*[.!]?$", re.I), {"action": "volume", "nivel": "mudo"}),
]
_VOLUME_LEVEL = re.compile(_LEAD + r"(?:coloca\s+|p[oõ]e\s+|deixa\s+)?(?:o\s+)?volume\s+(?:em|no|para|a)?\s*(\d{1,3})\s*%?\s*[.!]?$", re.I)


def match_media_action(text: str) -> Optional["QuickAction"]:
    """Music and volume commands, run at once without the model."""
    if len(text) > 80:
        return None
    level = _VOLUME_LEVEL.match(text)
    if level:
        return QuickAction(tool="apple_app", params={"action": "volume", "nivel": level.group(1)})
    for regex, params in _MEDIA:
        if regex.match(text):
            return QuickAction(tool="apple_app", params=dict(params))
    return None


_INFO_LEAD = r"^(?:(?:e a[ií]|ei|ok|oi|ola|olá|boa (?:noite|tarde)|bom dia|siri|jarvis|j[aá])[\s,.!]+)*(?:me (?:diga|fala|fale)\s+|(?:voc[eê] )?sabe(?:r)?\s+|pode me dizer\s+)?"
_INFO = [
    (re.compile(_INFO_LEAD + r"(?:que|quais)\s+horas?\s*(?:s[aã]o|[eé])?(?:\s+agora)?(?:\s+\S+)?\s*[?.!]*$", re.I), "hora"),
    (re.compile(_INFO_LEAD + r"(?:que\s+horas?|hor[aá]rio)\s*[?.!]*$", re.I), "hora"),
    (re.compile(_INFO_LEAD + r"(?:que|qual)\s+(?:[eé]\s+)?(?:o\s+|a\s+)?(?:dia|data)(?:\s+(?:[eé]\s+)?(?:de\s+)?hoje)?\s*[?.!]*$", re.I), "data"),
    (re.compile(_INFO_LEAD + r"(?:qual\s+)?(?:[eé]\s+|est[aá]\s+|a\s+|o\s+)*(?:temperatura|clima|tempo)(?:\s+(?:agora|hoje|l[aá] fora|em londrina))*\s*[?.!]*$", re.I), "clima"),
    (re.compile(_INFO_LEAD + r"quantos\s+graus(?:\s+(?:est[aá]|faz|t[aá]))?(?:\s+(?:agora|hoje|l[aá] fora|em londrina))*\s*[?.!]*$", re.I), "clima"),
]
_CALL_RE = re.compile(
    r"^(?:(?:e a[ií]|ei|ok|siri|jarvis|j[aá])[\s,.!]+)*(?:por favor\s+)?(?:lig(?:a|ue|ar)|telefon(?:a|e|ar)|cham(?:a|e|ar))\s+(?:para|pra|pro|com)\s+(?:o\s+|a\s+)?(?P<name>[^?.!]{2,40}?)\s*[?.!]*$",
    re.I,
)


class JarvisInfoTool:
    """Time, date and temperature, answered exactly without the model."""

    def execute(self, kind: str = "hora", **_: object):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from openjarvis.core.types import ToolResult
        from openjarvis.voice.greeting import GreetingSettings, fetch_temperature, spoken_time

        settings = GreetingSettings.load()
        now = datetime.now(ZoneInfo(settings.timezone))
        if kind == "data":
            months = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
                      "agosto", "setembro", "outubro", "novembro", "dezembro")
            days = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
            text = f"Hoje é {days[now.weekday()]}, {now.day} de {months[now.month - 1]} de {now.year}."
        elif kind == "clima":
            temp = fetch_temperature(settings, attempts=1)
            if temp is None:
                return ToolResult(tool_name="jarvis_info", content=f"Não consegui obter a temperatura de {settings.city} agora.", success=False)
            text = f"Em {settings.city} faz {int(round(temp))} graus."
        else:
            text = spoken_time(now) + "."
        return ToolResult(tool_name="jarvis_info", content=text, success=True)


# An open verb anywhere in the sentence and a site address in it:
# "eu quero que você abra no navegador um site chamado tessera.imb.br".
_OPEN_ANYWHERE = re.compile(r"\b(?:abr[aeio]|abrir|entr[ae]|acess[ae]|v[aá])\b", re.IGNORECASE)
_DOMAIN_TOKEN = re.compile(
    r"(?:https?://)?[\w-]+(?:\s*\.\s*[\w-]+)*\s*\.\s*(?:com|br|org|net|io|dev|ai|gov|edu|app|me|tv)\b(?:/\S*)?",
    re.IGNORECASE,
)


def _site_in_sentence(text: str) -> Optional[str]:
    if not _OPEN_ANYWHERE.search(text):
        return None
    from openjarvis.tools.mac_control import as_url, known_site

    for m in _DOMAIN_TOKEN.finditer(text):
        address = m.group(0)
        url = known_site(address) or as_url(address)
        if url:
            return url
    return None


# "quais são meus compromissos hoje", "abra os meus compromissos para hoje",
# "o que tem na agenda": today's events from the Calendar. Creating or
# changing an event, or another day, is left to the agent.
_AGENDA = re.compile(r"\b(?:compromiss\w*|agenda|eventos?|reuni(?:[aã]o|[oõ]es))\b", re.IGNORECASE)
_AGENDA_OTHER = re.compile(
    r"\b(?:cri\w*|marc\w*|agend(?:e|ar|ou)|adicion\w*|coloc\w*|nov[oa]|apag\w*|cancel\w*|mud\w*|remarc\w*|"
    r"amanh[aã]|ontem|semana|m[eê]s|segunda|ter[cç]a|quarta|quinta|sexta|s[aá]bado|domingo|dia\s+\d)",
    re.IGNORECASE,
)


def match_agenda(text: str) -> Optional["QuickAction"]:
    if len(text) > 100 or not _AGENDA.search(text) or _AGENDA_OTHER.search(text):
        return None
    return QuickAction(tool="apple_app", params={"action": "eventos_hoje"})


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
    if not text or len(text) > 120 or "\n" in text:
        return None
    for regex, kind in _INFO:
        if regex.match(text):
            return QuickAction(tool="jarvis_info", params={"kind": kind})
    call = _CALL_RE.match(text)
    if call:
        return QuickAction(tool="apple_app", params={"action": "ligar", "nome": call.group("name").strip()})
    media = match_media_action(text)
    if media is not None:
        return media
    site = _site_in_sentence(text)
    if site:
        return QuickAction(tool="mac_open", params={"target": site})
    agenda = match_agenda(text)
    if agenda is not None:
        return agenda
    if _COMPLEX.search(text):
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
    from openjarvis.tools.apple_apps import DONE as APPLE_DONE
    from openjarvis.tools.mac_control import DONE_HINT

    first = content.replace(DONE_HINT, "").replace(APPLE_DONE, "").splitlines()[0]
    if action.tool in ("apple_app", "jarvis_info"):
        return first
    spoken = str(next(iter(action.params.values()), "")).strip()
    if spoken.startswith("http"):
        spoken = "o site " + re.sub(r"^https?://(?:www\.)?", "", spoken).rstrip("/")
    if action.tool == "mac_close_app":
        if first.endswith("já estava fechado."):
            return first
        return f"Pronto, fechei {spoken}." if spoken else "Pronto, fechei."
    if first.startswith("Documento aberto:"):
        return f"Pronto, abri o documento {first.split(':', 1)[1].strip().rsplit('/', 1)[-1]}."
    return f"Pronto, abri {spoken}." if spoken else "Pronto."


_CLAIM = re.compile(
    # Claims that something was done, or lists of results; not mere mentions
    # (describing what JARVIS can do names reminders, events, notes...).
    r"\b(abri|fechei|iniciei|executei|encerrei|criei|agendei|adicionei|anotei|liguei|pausei|"
    r"vou (?:abrir|fechar|iniciar|criar|agendar|ligar|tocar|pausar)|abrindo|fechando|"
    r"(?:foi|foram|est[aá]|est[aã]o)\s+(?:abert|fechad|criad|agendad|adicionad|anotad|pausad|tocand)\w*|"
    r"volume\s+(?:em|no|para)\s+\d+|"
    r"aqui\s+est[aã]o\s+(?:os\s+|as\s+)?(?:seus\s+|suas\s+|meus\s+)?(?:eventos|lembretes|compromissos|notas))\b",
    re.IGNORECASE,
)
_ACTION_TOOLS = frozenset({"mac_open", "mac_close_app", "shell_exec", "apple_app"})
HONEST_FALLBACK = (
    "Não consegui confirmar que essa ação foi feita. Tente de forma direta, "
    "por exemplo: \"abra a pasta Downloads\"."
)


def _clean(text: str) -> str:
    from openjarvis.tools.apple_apps import DONE as APPLE_DONE
    from openjarvis.tools.mac_control import DONE_HINT

    return str(text).replace(DONE_HINT, "").replace(APPLE_DONE, "").strip()


def guard_unperformed_claim(reply: str, tool_results) -> str:
    """Never pass on an action or a result that did not happen.

    * Action tools ran but all failed: say the real error instead of the
      model's text (small models tend to report success anyway).
    * The reply claims an action or lists results while no action tool
      succeeded in this turn: replace it with an honest notice.
    """
    results = [
        r
        for r in (tool_results or [])
        if getattr(r, "tool_name", "") in _ACTION_TOOLS
        # Calls the action policy refused were never attempted.
        and not str(getattr(r, "content", "")).startswith("[Governance]")
    ]
    succeeded = [r for r in results if getattr(r, "success", False)]
    if results and not succeeded:
        last = _clean(getattr(results[-1], "content", "")) or "a ação falhou"
        return f"Não consegui concluir: {last}"
    if not reply or not _CLAIM.search(reply) or succeeded:
        return reply
    return HONEST_FALLBACK


__all__ = [
    "guard_unperformed_claim","QuickAction", "match_quick_action", "reply_for", "run_quick_action"]
