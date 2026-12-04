"""Apple apps tool: dates, AppleScript, and the instant music/volume commands."""

from __future__ import annotations

import sys
from datetime import datetime

import pytest

from openjarvis.server.quick_actions import match_quick_action
from openjarvis.tools import apple_apps
from openjarvis.tools.apple_apps import AppleAppTool, parse_when

NOW = datetime(2026, 12, 3, 15, 0)


def test_parse_when():
    assert parse_when("amanhã", "14:30", NOW) == datetime(2026, 12, 4, 14, 30)
    assert parse_when("10/12", "9h", NOW) == datetime(2026, 12, 10, 9, 0)
    assert parse_when("hoje", "15h45", NOW) == datetime(2026, 12, 3, 15, 45)
    with pytest.raises(ValueError):
        parse_when("semana que vem", "10:00", NOW)


@pytest.fixture
def scripts(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    sent = []

    def fake(script, timeout=20.0):
        sent.append(script)
        return True, "40" if "get volume settings" in script else ""

    monkeypatch.setattr(apple_apps, "_osascript", fake)
    return sent


def test_create_event_reminder_and_note(scripts):
    tool = AppleAppTool()
    r = tool.execute(action="evento_criar", titulo='Reunião "vendas"', data="amanhã", hora="10:00")
    assert r.success and "Evento criado" in r.content
    assert 'summary:"Reunião \\"vendas\\""' in scripts[-1]
    assert tool.execute(action="lembrete_criar", titulo="Comprar pão", data="hoje", hora="18:00").success
    assert "due date:dueDate" in scripts[-1]
    assert tool.execute(action="nota_criar", titulo="Ideias", texto="Jarvis no iPhone").success


def test_volume_and_music(scripts):
    tool = AppleAppTool()
    assert "Volume em 55%" in tool.execute(action="volume", nivel="aumentar").content
    assert "Volume em 30%" in tool.execute(action="volume", nivel="30").content
    assert tool.execute(action="musica", comando="pausar").content.startswith("Música pausada.")
    assert not tool.execute(action="musica", comando="dançar").success


@pytest.mark.parametrize(
    ("text", "params"),
    [
        ("pausa a música", {"action": "musica", "comando": "pausar"}),
        ("Jarvis, toca música", {"action": "musica", "comando": "tocar"}),
        ("próxima", {"action": "musica", "comando": "próxima"}),
        ("aumenta o volume", {"action": "volume", "nivel": "aumentar"}),
        ("coloca o volume em 30", {"action": "volume", "nivel": "30"}),
        ("silencia", {"action": "volume", "nivel": "mudo"}),
    ],
)
def test_instant_media_commands(text, params):
    action = match_quick_action(text)
    assert action is not None and action.tool == "apple_app" and action.params == params


@pytest.mark.parametrize("text", ["o que é bom para ouvir música?", "qual música está tocando?", "me fale sobre volume de vendas"])
def test_questions_are_not_media_commands(text):
    action = match_quick_action(text)
    assert action is None or action.tool != "apple_app"


def test_check_permissions_reports_each_app_and_closes_what_it_opened(monkeypatch):
    from openjarvis.tools import apple_apps

    calls = []

    def fake(script, timeout=20.0):
        calls.append(script)
        if script.endswith("is running"):
            return True, "true" if "Music" in script else "false"
        if "Contacts" in script and script.startswith("tell"):
            return False, "O macOS ainda não autorizou o JARVIS a controlar este app."
        return True, "1"

    monkeypatch.setattr(apple_apps, "_osascript", fake)
    results = apple_apps.check_permissions()

    assert [r["app"] for r in results] == list(apple_apps.PERMISSION_PROBES)
    assert [r["allowed"] for r in results] == [True, True, False, True, True]
    assert "autorizou" in results[2]["detail"]
    # Closed apps are quit again; Music was already open and stays.
    quits = [c for c in calls if c.endswith("to quit")]
    assert len(quits) == 4 and not any("Music" in q for q in quits)
