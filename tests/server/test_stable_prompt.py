"""The served agent keeps its prompt prefix identical between turns."""

from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from openjarvis.agents.simple import SimpleAgent
from openjarvis.core.types import Role
from openjarvis.prompt.builder import SystemPromptBuilder
from openjarvis.server.app import create_app
from openjarvis.server.stable_prompt import TURN_MEMO, TurnMemo, compose_turn


def _engine(replies):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["test-model"]
    engine.generate.side_effect = [
        {"content": r, "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        for r in replies
    ]
    return engine


def _client(engine):
    builder = SystemPromptBuilder(agent_template="Você é o Jarvis.")
    builder.defer_current_time = True
    agent = SimpleAgent(engine, "test-model", prompt_builder=builder)
    return TestClient(create_app(engine, "test-model", agent=agent))


def test_compose_and_memo_round_trip():
    memo = TurnMemo(max_entries=2)
    sent = compose_turn("Agora: 14:05", "Que horas são?")
    assert sent.endswith("Que horas são?") and "14:05" in sent
    memo.remember("Que horas são?", sent)
    assert memo.restore("Que horas são?") == sent
    assert memo.restore("outra") == "outra"
    memo.remember("a", "A")
    memo.remember("b", "B")
    assert memo.restore("Que horas são?") == "Que horas são?"  # evicted
    assert compose_turn("", "oi") == "oi"


def test_time_moves_to_the_user_turn_and_history_is_replayed_exactly():
    TURN_MEMO.clear()
    engine = _engine(["Paris.", "Madri."])
    client = _client(engine)

    first = [{"role": "user", "content": "Capital da França?"}]
    assert client.post("/v1/chat/completions", json={"model": "test-model", "messages": first}).status_code == 200
    sent_first = engine.generate.call_args_list[0].args[0]
    system_first = [m for m in sent_first if m.role == Role.SYSTEM][0].content
    assert "Current Time" not in system_first
    assert "Agora são" in sent_first[-1].content
    first_turn_as_sent = sent_first[-1].content

    follow_up = first + [
        {"role": "assistant", "content": "Paris."},
        {"role": "user", "content": "E da Espanha?"},
    ]
    assert client.post("/v1/chat/completions", json={"model": "test-model", "messages": follow_up}).status_code == 200
    sent_second = engine.generate.call_args_list[1].args[0]
    system_second = [m for m in sent_second if m.role == Role.SYSTEM][0].content

    # Same system prompt and the earlier turn exactly as the model first saw
    # it, so the second prompt extends the first one.
    assert system_second == system_first
    assert sent_second[1].content == first_turn_as_sent
    assert sent_second[-1].content.endswith("E da Espanha?")


def test_time_is_written_in_plain_brazilian_portuguese():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from openjarvis.server.stable_prompt import portuguese_time

    now = datetime(2026, 12, 2, 1, 5, tzinfo=ZoneInfo("America/Sao_Paulo"))
    assert portuguese_time("America/Sao_Paulo", now) == (
        "Agora são 01:05 de quarta-feira, 02/12/2026 (horário de Brasília, já convertido)."
    )
