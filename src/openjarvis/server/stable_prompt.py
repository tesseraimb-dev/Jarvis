"""Keep the served agent's prompt prefix stable between turns.

Local engines (Ollama, and its MLX runner in particular with hybrid models
such as Qwen3.5) only skip re-processing the prompt when the new request
*extends* the previous one exactly. JARVIS used to put the current time and
the memory retrieved for each question inside the system message, so every
question changed the very beginning of the prompt and the whole system
prompt plus tool schemas (about 3,000 tokens) was processed again: 17-25 s
per reply on a MacBook Air, against under a second for a continued prompt.

Instead, the system message stays fixed and the per-turn context (time and
memory) is attached to the user's message. Clients resend the plain text of
earlier turns, so the server remembers the exact text it sent for each one
and restores it, keeping the history byte-identical to what the model saw.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

_NOTE_HEADER = "[Contexto automático desta mensagem; use só se for relevante]"
_QUESTION_HEADER = "[Mensagem do usuário]"


def compose_turn(note: str, text: str) -> str:
    """The user's message with the per-turn context in front of it."""
    if not note.strip():
        return text
    return f"{_NOTE_HEADER}\n{note.strip()}\n\n{_QUESTION_HEADER}\n{text}"


class TurnMemo:
    """Remembers the exact user turn sent for a given plain text (LRU)."""

    def __init__(self, max_entries: int = 1024) -> None:
        self._max = max_entries
        self._items: OrderedDict[str, str] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()

    def remember(self, plain: str, sent: str) -> None:
        if not plain or plain == sent:
            return
        key = self._key(plain)
        with self._lock:
            self._items[key] = sent
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)

    def restore(self, plain: str) -> str:
        if not plain:
            return plain
        key = self._key(plain)
        with self._lock:
            sent = self._items.get(key)
            if sent is not None:
                self._items.move_to_end(key)
        return sent if sent is not None else plain

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


TURN_MEMO = TurnMemo()


_WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")


def portuguese_time(configured: str = "", now=None) -> str:
    """The user's local date and time, written in unambiguous pt-BR.

    Small models misread ISO timestamps with English weekdays ("Wednesday
    2026-12-02 01:05" became "20 de dezembro, 13:05"); a plain Brazilian
    format is read correctly.
    """
    from datetime import datetime

    from openjarvis.prompt.time_context import resolve_timezone

    name, zone = resolve_timezone(configured)
    local = (now or datetime.now(zone)).astimezone(zone)
    offset = local.utcoffset()
    minutes = int(offset.total_seconds() // 60) if offset is not None else 0
    sign = "+" if minutes >= 0 else "-"
    utc = f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"
    zone_label = f"{name}, {utc}" if name else utc
    return (
        f"Agora são {local.strftime('%H:%M')} de {_WEEKDAYS[local.weekday()]}, "
        f"{local.strftime('%d/%m/%Y')} ({zone_label})."
    )


def time_note(agent) -> str:
    """The current time the agent's system prompt left out, if any."""
    builder = getattr(agent, "_prompt_builder", None)
    if builder is None or getattr(builder, "defer_current_time", False) is not True:
        return ""
    try:
        sp = getattr(builder, "_sp_config", None)
        if sp is not None and not getattr(sp, "include_current_time", True):
            return ""
        return portuguese_time(getattr(sp, "timezone", "") or "")
    except Exception:
        return ""


__all__ = ["TURN_MEMO", "TurnMemo", "compose_turn", "time_note"]
