"""Short Mac commands run at once, without the language model."""

from __future__ import annotations

import pytest

from openjarvis.server.quick_actions import QuickAction, match_quick_action, reply_for


@pytest.mark.parametrize(
    ("text", "tool", "target"),
    [
        ("Abra o navegador", "mac_open", "o navegador"),
        ("Jarvis, abre a calculadora.", "mac_open", "a calculadora"),
        ("abrir youtube.com", "mac_open", "https://youtube.com"),
        ("pode abrir o Spotify, por favor?", "mac_open", "o Spotify"),
        ("feche a Calculadora", "mac_close_app", "a Calculadora"),
        ("Encerre o Safari agora", "mac_close_app", "o Safari"),
        ("Cheers, abro navegador.", "mac_open", "navegador"),
        ("abri o Spotify", "mac_open", "o Spotify"),
        ("Abra a pasta Downloads e depois me diga o que fez", "mac_open", "a pasta Downloads"),
        ("abra o site do g1 e me avise quando abrir", "mac_open", "o site do g1"),
    ],
)
def test_matches_simple_commands(text, tool, target):
    action = match_quick_action(text)
    assert action is not None
    assert action.tool == tool
    assert list(action.params.values()) == [target]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "abra o relatório e me resuma",
        "abra o e-mail e envie uma resposta para o João",
        "qual app eu abro para editar fotos?",
        "abra uma pesquisa sobre o clima amanhã em São Paulo e Rio de Janeiro",
        "feche os olhos e imagine uma praia",
    ],
)
def test_leaves_everything_else_to_the_agent(text):
    assert match_quick_action(text) is None


def test_voice_hint_is_ignored():
    from openjarvis.voice.service import VOICE_HINT

    action = match_quick_action("abra o navegador" + VOICE_HINT)
    assert action is not None and action.params == {"target": "o navegador"}


def test_replies():
    assert reply_for(QuickAction("mac_open", {"target": "a calculadora"}), True, "Aplicativo aberto: Calculator") == "Pronto, abri a calculadora."
    assert reply_for(QuickAction("mac_close_app", {"app": "o Safari"}), True, "Aplicativo fechado: Safari") == "Pronto, fechei o Safari."
    assert reply_for(QuickAction("mac_open", {"target": "relatorio"}), True, "Documento aberto: /Users/x/relatorio.pdf") == "Pronto, abri o documento relatorio.pdf."
    assert reply_for(QuickAction("mac_open", {"target": "x"}), False, "Não encontrei.") == "Não encontrei."


def test_chat_route_runs_quick_action_without_the_model(monkeypatch):
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from openjarvis.agents.simple import SimpleAgent
    from openjarvis.server.app import create_app
    from openjarvis.tools import mac_control
    from openjarvis.tools.mac_control import MacOpenTool

    calls = []

    def fake_execute(self, **params):
        calls.append(params)
        from openjarvis.core.types import ToolResult

        return ToolResult(tool_name="mac_open", content="Aplicativo aberto: Calculator", success=True)

    monkeypatch.setattr(MacOpenTool, "execute", fake_execute)
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["m"]
    agent = SimpleAgent(engine, "m")
    agent._tools = [MacOpenTool()]
    client = TestClient(create_app(engine, "m", agent=agent))
    resp = client.post(
        "/v1/chat/completions",
        json={"model": "m", "messages": [{"role": "user", "content": "Abra a calculadora"}]},
    )
    assert resp.status_code == 200
    assert resp.json()["choices"][0]["message"]["content"] == "Pronto, abri a calculadora."
    assert calls == [{"target": "a calculadora"}]
    engine.generate.assert_not_called()
    assert mac_control is not None


def test_guard_replaces_claims_no_tool_performed():
    from types import SimpleNamespace

    from openjarvis.server.quick_actions import HONEST_FALLBACK, guard_unperformed_claim

    searched = [SimpleNamespace(tool_name="mac_find_files", success=True)]
    opened = [SimpleNamespace(tool_name="mac_open", success=True)]
    assert guard_unperformed_claim("A pasta Downloads foi aberta.", searched) == HONEST_FALLBACK
    assert guard_unperformed_claim("A pasta Downloads foi aberta.", opened) == "A pasta Downloads foi aberta."
    assert guard_unperformed_claim("A capital da Itália é Roma.", []) == "A capital da Itália é Roma."


def test_failed_actions_are_reported_not_hidden():
    from types import SimpleNamespace

    from openjarvis.server.quick_actions import guard_unperformed_claim

    failed = [SimpleNamespace(tool_name="apple_app", success=False, content="O app demorou demais para responder.")]
    assert guard_unperformed_claim("O lembrete foi criado para amanhã às 9h.", failed) == (
        "Não consegui concluir: O app demorou demais para responder."
    )
    # Inventing calendar results without any tool is replaced too.
    assert "Não consegui confirmar" in guard_unperformed_claim("Aqui estão os eventos de hoje: Reunião às 14h", [])
    ok = [SimpleNamespace(tool_name="apple_app", success=True, content="Lembrete criado: X.")]
    assert guard_unperformed_claim("O lembrete foi criado.", ok) == "O lembrete foi criado."


def test_describing_capabilities_is_not_a_claim():
    from openjarvis.server.quick_actions import guard_unperformed_claim

    reply = "Posso abrir apps, criar lembretes e eventos, fazer notas, controlar o volume e a música."
    assert guard_unperformed_claim(reply, []) == reply
    assert "Não consegui confirmar" in guard_unperformed_claim("Pronto, o lembrete foi criado.", [])
    assert "Não consegui confirmar" in guard_unperformed_claim("Aqui estão os seus eventos: reunião às 14h", [])


@pytest.mark.parametrize(
    "said",
    [
        "Entra no site téssera.ymb.br.",
        "Abra téssera.imb.br",
        "eu quero que você abra no navegador um site chamado tesera.imb.br.",
    ],
)
def test_my_site_opens_from_any_phrasing(monkeypatch, tmp_path, said):
    import json

    from openjarvis.tools import mac_control

    path = tmp_path / "sites.json"
    path.write_text(json.dumps({"tessera": "https://tessera.imb.br"}), encoding="utf-8")
    monkeypatch.setattr(mac_control, "sites_path", lambda: path)
    action = match_quick_action(said)
    assert action is not None and action.tool == "mac_open"
    assert action.params["target"] == "https://tessera.imb.br"


def test_future_claim_without_action_is_not_passed_on():
    from openjarvis.server.quick_actions import HONEST_FALLBACK, guard_unperformed_claim

    said = "Vou abrir o site tesera.imb.br no seu navegador agora mesmo!"
    assert guard_unperformed_claim(said, []) == HONEST_FALLBACK


@pytest.mark.parametrize(
    "said",
    [
        "Abra os meus compromissos para hoje.",
        "Quais são os meus compromissos para hoje?",
        "Jarvis, o que tem na minha agenda?",
        "tenho alguma reunião hoje",
        "Mostre meus eventos de hoje",
    ],
)
def test_agenda_questions_read_the_calendar(said):
    action = match_quick_action(said)
    assert action is not None
    assert (action.tool, action.params) == ("apple_app", {"action": "eventos_hoje"})


@pytest.mark.parametrize(
    "said",
    [
        "Crie um evento amanhã às 10 horas",
        "Quais são meus compromissos de amanhã?",
        "agende uma reunião com o João",
        "cancela a reunião das três",
    ],
)
def test_other_agenda_requests_go_to_the_agent(said):
    action = match_quick_action(said)
    assert action is None or action.params.get("action") != "eventos_hoje"
    assert action is None or action.tool != "mac_open"
