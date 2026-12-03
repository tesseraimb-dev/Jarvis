"""Remote commands (iPhone): token required, same pipeline as the voice."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.server import remote_routes
from openjarvis.server.app import create_app


@pytest.fixture
def token_file(tmp_path, monkeypatch):
    path = tmp_path / "remote_token"
    monkeypatch.setattr(remote_routes, "token_path", lambda: path)
    return path


def _client(agent=None):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["m"]
    return TestClient(create_app(engine, "m", agent=agent))


def test_off_without_a_token(token_file):
    resp = _client().post("/v1/jarvis/remote/command", json={"texto": "oi"})
    assert resp.status_code == 403


def test_wrong_token_is_refused(token_file):
    remote_routes.create_token(token_file)
    resp = _client().post(
        "/v1/jarvis/remote/command", json={"texto": "oi"}, headers={"Authorization": "Bearer errado"}
    )
    assert resp.status_code == 401


def test_token_file_is_private_and_stable(token_file):
    first = remote_routes.create_token(token_file)
    assert remote_routes.create_token(token_file) == first
    assert oct(token_file.stat().st_mode & 0o777) == "0o600"


def test_quick_action_runs_from_the_iphone(token_file, monkeypatch):
    from openjarvis.agents.simple import SimpleAgent
    from openjarvis.core.types import ToolResult
    from openjarvis.tools.mac_control import MacOpenTool

    monkeypatch.setattr(
        MacOpenTool, "execute", lambda self, **p: ToolResult(tool_name="mac_open", content="Aplicativo aberto: Safari", success=True)
    )
    engine = MagicMock()
    agent = SimpleAgent(engine, "m")
    agent._tools = [MacOpenTool()]
    token = remote_routes.create_token(token_file)
    resp = _client(agent).post(
        "/v1/jarvis/remote/command",
        json={"texto": "abra o navegador"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"resposta": "Pronto, abri o navegador."}
    engine.generate.assert_not_called()
