"""Regressions from real requests: no tool runs the user did not ask for."""

from __future__ import annotations

import pytest

from openjarvis.server.action_policy import tool_allowed
from openjarvis.server.quick_actions import match_quick_action


@pytest.mark.parametrize(
    ("said", "name", "args"),
    [
        ("que horas são", "mac_open", {"target": "Calculadora"}),
        ("que dia é hoje?", "mac_open", {"target": "Calculadora"}),
        ("qual a data de hoje?", "mac_open", {"target": "Safari"}),
        ("Já ligue para Vicente Zulian", "mac_open", {"target": "tel:+5511999999999"}),
        ("Já ligue para Vicente Zulian", "apple_app", {"action": "ligar", "numero": "+5511999999999"}),
        ("qual a temperatura agora?", "apple_app", {"action": "volume", "nivel": "50"}),
        ("me fale sobre Roma", "apple_app", {"action": "lembrete_criar", "titulo": "Roma"}),
        # Seen in the traces: a file search for a general question, the
        # calculator to "work out" the time.
        ("e você sabe a capital da França?", "mac_find_files", {"query": "capital da França"}),
        ("que horas são", "calculator", {"expression": "20:08 - 3*60"}),
        ("me conte uma piada", "shell_exec", {"command": "fortune"}),
        ("como você está?", "file_read", {"path": "~/notas.txt"}),
    ],
)
def test_unrequested_actions_are_refused(said, name, args):
    assert tool_allowed(said, name, args) is False


@pytest.mark.parametrize(
    ("said", "name", "args"),
    [
        ("abra a calculadora", "mac_open", {"target": "Calculadora"}),
        ("feche o Safari", "mac_close_app", {"app": "Safari"}),
        ("ligue para Vicente Zulian", "apple_app", {"action": "ligar", "nome": "Vicente Zulian"}),
        ("ligue para 43 99876-5432", "apple_app", {"action": "ligar", "numero": "+5543998765432"}),
        ("crie um lembrete amanhã às 9h", "apple_app", {"action": "lembrete_criar", "titulo": "x"}),
        ("quais são meus eventos de hoje?", "apple_app", {"action": "eventos_hoje"}),
        ("quanto é 15 vezes 3", "calculator", {"expression": "15*3"}),
        ("procure o arquivo do contrato", "mac_find_files", {"query": "contrato"}),
        ("onde está a planilha de vendas?", "mac_find_files", {"query": "vendas"}),
        ("leia o arquivo notas.txt", "file_read", {"path": "notas.txt"}),
        ("rode no terminal o comando ls", "shell_exec", {"command": "ls"}),
    ],
)
def test_requested_actions_are_allowed(said, name, args):
    assert tool_allowed(said, name, args) is True


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("que horas são?", "hora"),
        ("Boa noite que horas são Jaques", "hora"),
        ("horas são", None),
        ("que dia é hoje?", "data"),
        ("qual a data de hoje?", "data"),
        ("qual a temperatura agora?", "clima"),
        ("quantos graus está fazendo", None),
        ("quantos graus faz agora?", "clima"),
    ],
)
def test_time_date_and_weather_are_answered_directly(text, kind):
    action = match_quick_action(text)
    if kind is None:
        assert action is None or action.tool != "jarvis_info"
    else:
        assert action is not None and action.tool == "jarvis_info" and action.params == {"kind": kind}


def test_call_by_contact_name_never_by_invented_number():
    action = match_quick_action("Já ligue para Vicente Zulian")
    assert action is not None
    assert action.params == {"action": "ligar", "nome": "Vicente Zulian"}


def test_info_tool_answers():
    from openjarvis.server.quick_actions import JarvisInfoTool

    result = JarvisInfoTool().execute(kind="hora")
    assert result.success and result.content.startswith("Agora")
    assert JarvisInfoTool().execute(kind="data").content.startswith("Hoje é ")
