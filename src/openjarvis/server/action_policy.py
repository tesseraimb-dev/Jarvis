"""Only act on the Mac when the user asked for that kind of action.

Small local models call tools on their own (opening the Calculator to "work
out" the time, inventing a phone number to call). Every tool call of the
served agent passes through ``tool_allowed`` with the user's own words: an
app is opened only when the user asked to open something, a call only when
they asked to call, and never to a number they did not say.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict

_OPEN = re.compile(r"\b(abr\w*|inici\w*|lanc\w*|execut\w*|mostr\w*|entr\w* n[oa]|acess\w*|va para|open)\b")
_CLOSE = re.compile(r"\b(fech\w*|encerr\w*|sai\w* d[oa]|quit|close)\b")
_CALL = re.compile(r"\b(lig\w*|telefon\w*|cham\w*|facetime|call)\b")
_CREATE = re.compile(r"\b(cri\w*|agend\w*|marc\w*|lembr\w*|anot\w*|adicion\w*|nota|evento|compromisso|reuniao)\b")
_MEDIA = re.compile(r"\b(musica|toc\w*|paus\w*|volume|som|mud\w*|proxima|anterior|silenci\w*|play)\b")
_FIND = re.compile(
    r"\b(procur\w*|ach\w*|encontr\w*|localiz\w*|busqu\w*|busc\w*|arquivos?|pastas?|documentos?|"
    r"planilhas?|pdf|onde (esta|estao|fica|ficam|salvei|guardei)|find)\b"
)
_READ = re.compile(r"\b(le|ler|leia|lendo|abr\w*|mostr\w*|resum\w*|conteudo|arquivos?|documentos?|read)\b")
_SHELL = re.compile(r"\b(terminal|comando|shell|script|bash|zsh|instal\w*|execut\w*)\b")
_MATH = re.compile(r"(\d|\b(calcul\w*|quanto (e|da)|soma|some|subtrai\w*|multiplic\w*|divid\w*|vezes|mais|menos|porcent\w*|raiz)\b)")
_URL_SCHEMES = re.compile(r"^\s*(tel|telprompt|facetime|facetime-audio|sms|mailto|imessage)\s*:", re.I)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def tool_allowed(user_text: str, name: str, args: Dict[str, Any]) -> bool:
    """Whether the served agent may run ``name`` for this request."""
    said = normalize(user_text)
    if name in ("mac_open", "mac_close_app"):
        target = str(args.get("target") or args.get("app") or "")
        if _URL_SCHEMES.match(target):
            return False  # calls and messages go through apple_app with a real contact
        return bool((_OPEN if name == "mac_open" else _CLOSE).search(said))
    if name == "apple_app":
        action = str(args.get("action") or "")
        if action == "ligar":
            if not _CALL.search(said):
                return False
            number = _digits(str(args.get("numero") or ""))
            # A number may only come from the user's own words.
            return not number or number[-8:] in _digits(said)
        if action in ("evento_criar", "lembrete_criar", "nota_criar"):
            return bool(_CREATE.search(said))
        if action in ("musica", "volume"):
            return bool(_MEDIA.search(said))
        return True
    # Small models reach for these on their own ("capital da França" ->
    # file search, "que horas são" -> calculator); only when the user's
    # words call for them.
    if name == "mac_find_files":
        return bool(_FIND.search(said))
    if name == "file_read":
        return bool(_READ.search(said))
    if name == "shell_exec":
        return bool(_SHELL.search(said))
    if name == "calculator":
        return bool(_MATH.search(said))
    return True


__all__ = ["normalize", "tool_allowed"]
