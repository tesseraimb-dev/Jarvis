"""Native Apple apps for JARVIS: Calendar, Reminders, Notes, Music, volume.

One tool with an ``action`` keeps the prompt small for local models. Each
action runs a short AppleScript and reports exactly what happened. The first
time an app is controlled, macOS asks once to allow the automation.
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime, timedelta
from typing import Any, Optional, Tuple

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

DONE = " Tarefa concluída: não chame mais ferramentas para isso; responda ao usuário em uma frase."

ACTIONS = (
    "evento_criar",
    "eventos_hoje",
    "lembrete_criar",
    "lembretes_listar",
    "nota_criar",
    "musica",
    "volume",
    "ligar",
)


def _esc(text: str) -> str:
    """Quote ``text`` for an AppleScript string literal."""
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def _osascript(script: str, timeout: float = 20.0) -> Tuple[bool, str]:
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "O app demorou demais para responder."
    if res.returncode != 0:
        err = res.stderr.strip()
        if "-1743" in err or "Not authorized" in err:
            return False, "O macOS ainda não autorizou o JARVIS a controlar este app. Permita em Ajustes do Sistema → Privacidade e Segurança → Automação."
        return False, err or "Falhou."
    return True, res.stdout.strip()


def parse_when(date: str = "", time: str = "", now: Optional[datetime] = None) -> datetime:
    """'hoje' / 'amanhã' / 'DD/MM' / 'DD/MM/AAAA' and 'HH:MM' / '15h' / '15h30'."""
    now = now or datetime.now()
    d = (date or "hoje").strip().lower()
    if d in ("hoje", "today", ""):
        day = now.date()
    elif d in ("amanhã", "amanha", "tomorrow"):
        day = (now + timedelta(days=1)).date()
    elif d in ("depois de amanhã", "depois de amanha"):
        day = (now + timedelta(days=2)).date()
    else:
        m = re.match(r"^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?$", d)
        if not m:
            raise ValueError(f"Data não entendida: {date}")
        year = int(m.group(3)) if m.group(3) else now.year
        if year < 100:
            year += 2000
        day = datetime(year, int(m.group(2)), int(m.group(1))).date()
    t = (time or "09:00").strip().lower().replace(" ", "")
    m = re.match(r"^(\d{1,2})(?:[:h](\d{2})?)?h?$", t)
    if not m:
        raise ValueError(f"Horário não entendido: {time}")
    return datetime(day.year, day.month, day.day, int(m.group(1)), int(m.group(2) or 0))


def _as_date(var: str, when: datetime) -> str:
    """AppleScript lines setting ``var`` to ``when`` without locale parsing."""
    return (
        f"set {var} to current date\n"
        f"set day of {var} to 1\n"
        f"set year of {var} to {when.year}\n"
        f"set month of {var} to {when.month}\n"
        f"set day of {var} to {when.day}\n"
        f"set hours of {var} to {when.hour}\n"
        f"set minutes of {var} to {when.minute}\n"
        f"set seconds of {var} to 0\n"
    )


def run_action(action: str, p: dict) -> Tuple[bool, str]:
    action = (action or "").strip().lower()
    if action == "evento_criar":
        title = str(p.get("titulo") or "").strip()
        if not title:
            return False, "Informe o título do evento."
        try:
            start = parse_when(str(p.get("data") or ""), str(p.get("hora") or ""))
        except ValueError as exc:
            return False, str(exc)
        minutes = int(p.get("duracao_min") or 60)
        script = (
            _as_date("startDate", start)
            + f"set endDate to startDate + ({minutes} * minutes)\n"
            + 'tell application "Calendar"\n'
            + "  set cal to first calendar whose writable is true\n"
            + f'  make new event at end of events of cal with properties {{summary:"{_esc(title)}", start date:startDate, end date:endDate}}\n'
            + "end tell"
        )
        ok, out = _osascript(script)
        return ok, (f"Evento criado: {title}, {start:%d/%m/%Y às %H:%M}." if ok else out)

    if action == "eventos_hoje":
        script = (
            "set d0 to current date\nset time of d0 to 0\nset d1 to d0 + (1 * days)\n"
            'set out to ""\n'
            'tell application "Calendar"\n'
            "  repeat with c in calendars\n"
            "    repeat with e in (every event of c whose start date ≥ d0 and start date < d1)\n"
            "      set h to (hours of (start date of e)) as string\n"
            "      set m to text -2 thru -1 of (\"0\" & ((minutes of (start date of e)) as string))\n"
            '      set out to out & h & ":" & m & " " & (summary of e) & linefeed\n'
            "    end repeat\n"
            "  end repeat\n"
            "end tell\nreturn out"
        )
        ok, out = _osascript(script, timeout=30)
        if not ok:
            return ok, out
        lines = sorted(line for line in out.splitlines() if line.strip())
        return True, ("Hoje: " + "; ".join(lines)) if lines else "Nenhum evento hoje."

    if action == "lembrete_criar":
        title = str(p.get("titulo") or "").strip()
        if not title:
            return False, "Informe o lembrete."
        props = f'name:"{_esc(title)}"'
        prefix = ""
        if p.get("data") or p.get("hora"):
            try:
                due = parse_when(str(p.get("data") or "hoje"), str(p.get("hora") or ""))
            except ValueError as exc:
                return False, str(exc)
            prefix = _as_date("dueDate", due)
            props += ", due date:dueDate"
        script = prefix + f'tell application "Reminders" to make new reminder with properties {{{props}}}'
        ok, out = _osascript(script)
        return ok, (f"Lembrete criado: {title}." if ok else out)

    if action == "lembretes_listar":
        script = (
            'tell application "Reminders"\n'
            "  set out to name of (reminders whose completed is false)\n"
            "end tell\n"
            "set AppleScript's text item delimiters to \"; \"\nreturn out as text"
        )
        ok, out = _osascript(script, timeout=30)
        return ok, (f"Lembretes pendentes: {out}" if ok and out else ("Nenhum lembrete pendente." if ok else out))

    if action == "nota_criar":
        title = str(p.get("titulo") or "Nota do JARVIS").strip()
        body = str(p.get("texto") or "").strip()
        html = f"<h1>{_esc(title)}</h1><div>{_esc(body)}</div>"
        ok, out = _osascript(f'tell application "Notes" to make new note with properties {{body:"{html}"}}')
        return ok, (f"Nota criada: {title}." if ok else out)

    if action == "musica":
        cmd = str(p.get("comando") or "").strip().lower()
        verbs = {
            "tocar": "play", "play": "play", "continuar": "play",
            "pausar": "pause", "pause": "pause", "parar": "pause",
            "proxima": "next track", "próxima": "next track", "next": "next track",
            "anterior": "previous track", "voltar": "previous track",
        }
        verb = verbs.get(cmd)
        if not verb:
            return False, "Comando de música: tocar, pausar, próxima ou anterior."
        ok, out = _osascript(f'tell application "Music" to {verb}')
        return ok, ({"play": "Tocando.", "pause": "Música pausada.", "next track": "Próxima música.", "previous track": "Música anterior."}[verb] if ok else out)

    if action == "volume":
        raw = str(p.get("nivel") or "").strip().lower()
        if raw in ("mudo", "mute", "silenciar"):
            ok, out = _osascript("set volume with output muted")
            return ok, ("Som no mudo." if ok else out)
        ok, current = _osascript("output volume of (get volume settings)")
        if not ok:
            return ok, current
        level = int(current or 50)
        if raw in ("aumentar", "mais", "up", "+"):
            level = min(100, level + 15)
        elif raw in ("diminuir", "menos", "down", "-"):
            level = max(0, level - 15)
        else:
            m = re.search(r"\d{1,3}", raw)
            if not m:
                return False, "Diga um nível de 0 a 100, aumentar, diminuir ou mudo."
            level = max(0, min(100, int(m.group())))
        ok, out = _osascript(f"set volume output volume {level} without output muted")
        return ok, (f"Volume em {level}%." if ok else out)

    if action == "ligar":
        number = re.sub(r"[^\d+]", "", str(p.get("numero") or ""))
        name = str(p.get("nome") or "").strip()
        if not number:
            if not name:
                return False, "Diga o nome do contato."
            script = (
                'tell application "Contacts"\n'
                f'  set ps to (every person whose name contains "{_esc(name)}")\n'
                '  if (count of ps) is 0 then return ""\n'
                "  set p to item 1 of ps\n"
                '  if (count of phones of p) is 0 then return (name of p) & "|"\n'
                '  return (name of p) & "|" & (value of first phone of p)\n'
                "end tell"
            )
            ok, out = _osascript(script)
            if not ok:
                return ok, out
            if not out:
                return False, f"Não encontrei {name} nos seus Contatos."
            found, _, phone = out.partition("|")
            number = re.sub(r"[^\d+]", "", phone)
            if not number:
                return False, f"{found} não tem telefone nos Contatos."
            name = found
        res = subprocess.run(["open", f"tel:{number}"], capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            return False, f"Não consegui iniciar a chamada: {res.stderr.strip()}"
        who = name or number
        return True, f"Chamando {who} pelo iPhone. Confirme a chamada na tela do Mac."

    return False, f"Ação desconhecida: {action}. Use uma de: {', '.join(ACTIONS)}."


# Read-only AppleScript per app: running it from the JARVIS server makes
# macOS ask once to allow the automation (Privacy & Security -> Automation).
PERMISSION_PROBES = {
    "Calendário": ("Calendar", "count calendars"),
    "Lembretes": ("Reminders", "count lists"),
    "Contatos": ("Contacts", "count people"),
    "Notas": ("Notes", "count notes"),
    "Música": ("Music", "player state as string"),
}


def check_permissions(timeout: float = 90.0) -> list:
    """Ask each Apple app for something harmless and report which ones the
    server may control. Apps that were closed are closed again afterwards."""
    results = []
    for label, (app, command) in PERMISSION_PROBES.items():
        _ok, running = _osascript(f'application "{app}" is running')
        ok, out = _osascript(f'tell application "{app}" to {command}', timeout=timeout)
        if running.strip() == "false":
            _osascript(f'tell application "{app}" to quit')
        results.append({"app": label, "allowed": ok, "detail": "" if ok else out})
    return results


@ToolRegistry.register("apple_app")
class AppleAppTool(BaseTool):
    """Calendar, Reminders, Notes, Music and volume on the Mac."""

    tool_id = "apple_app"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="apple_app",
            description=(
                "Usa os apps da Apple no Mac. Ações: evento_criar (titulo, data, hora, duracao_min), "
                "eventos_hoje, lembrete_criar (titulo, data, hora), lembretes_listar, "
                "nota_criar (titulo, texto), musica (comando: tocar/pausar/próxima/anterior), "
                "volume (nivel: 0-100, aumentar, diminuir, mudo), "
                "ligar (nome do contato; nunca invente números). "
                "data: hoje, amanhã ou DD/MM; hora: HH:MM."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "titulo": {"type": "string"},
                    "texto": {"type": "string"},
                    "data": {"type": "string"},
                    "hora": {"type": "string"},
                    "duracao_min": {"type": "integer"},
                    "comando": {"type": "string"},
                    "nivel": {"type": "string"},
                    "nome": {"type": "string"},
                    "numero": {"type": "string"},
                },
                "required": ["action"],
            },
            category="system",
            timeout_seconds=40.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        if sys.platform != "darwin":
            return ToolResult(tool_name="apple_app", content="Disponível só no macOS.", success=False)
        ok, text = run_action(str(params.get("action") or ""), params)
        return ToolResult(tool_name="apple_app", content=text + (DONE if ok else ""), success=ok)


__all__ = ["ACTIONS", "PERMISSION_PROBES", "AppleAppTool", "check_permissions", "parse_when", "run_action"]
