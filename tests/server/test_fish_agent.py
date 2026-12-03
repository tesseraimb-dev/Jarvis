"""fish.audio voice agent: sessions via the server, Mac tools, presence."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from openjarvis.server import fish_agent
from openjarvis.server.app import create_app


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "fish_audio.json"
    monkeypatch.setattr(fish_agent, "settings_path", lambda: path)
    monkeypatch.delenv("FISH_API_KEY", raising=False)
    monkeypatch.delenv("FISH_AGENT_ID", raising=False)
    return path


@pytest.fixture
def client():
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["m"]
    return TestClient(create_app(engine, "m"))


def test_config_never_exposes_the_key(client, settings_file):
    settings_file.write_text(json.dumps({"api_key": "secret"}))
    body = client.get("/v1/jarvis/agent/config").json()
    assert body == {"agent_id": fish_agent.DEFAULT_AGENT_ID, "configured": True, "enabled": False}
    assert "secret" not in json.dumps(body)


def test_session_requires_a_key(client, settings_file):
    resp = client.post("/v1/jarvis/agent/session")
    assert resp.status_code == 412


def test_session_is_created_with_the_key_and_passed_through(client, settings_file, monkeypatch):
    settings_file.write_text(json.dumps({"api_key": "secret"}))
    seen = {}
    token = {"session_id": "s1", "transport": "livekit", "livekit_url": "wss://x", "token": "t"}

    async def fake_post(self, url, json=None, headers=None):
        seen.update(url=url, body=json, headers=headers)
        return httpx.Response(201, json=token, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    resp = client.post("/v1/jarvis/agent/session")
    assert resp.status_code == 200
    assert resp.json() == token
    assert seen["headers"]["Authorization"] == "Bearer secret"
    assert seen["body"]["agent_id"] == fish_agent.DEFAULT_AGENT_ID
    assert seen["body"]["timezone"] == "America/Sao_Paulo"


def test_unpublished_agent_error_is_explained(client, settings_file, monkeypatch):
    settings_file.write_text(json.dumps({"api_key": "secret"}))

    async def fake_post(self, url, json=None, headers=None):
        return httpx.Response(409, json={"detail": "no version"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    resp = client.post("/v1/jarvis/agent/session")
    assert resp.status_code == 409
    assert "publicado" in resp.json()["detail"]


def test_wake_request_and_agent_state_drive_presence(client, settings_file):
    settings_file.write_text(json.dumps({"api_key": "secret", "agent_enabled": True}))
    hb = client.post("/v1/jarvis/voice/heartbeat", json={}).json()
    assert hb["agent_mode"] is True and hb["agent_active"] is False

    client.post("/v1/jarvis/agent/request")
    snap = client.get("/v1/jarvis/status").json()["presence"]
    assert snap["agent"]["requests"] == 1

    client.post("/v1/jarvis/agent/status", json={"active": True, "mode": "speaking"})
    snap = client.get("/v1/jarvis/status").json()["presence"]
    assert snap["state"] == "speaking"
    assert client.post("/v1/jarvis/voice/heartbeat", json={}).json()["agent_active"] is True

    client.post("/v1/jarvis/agent/status", json={"active": False})
    assert client.get("/v1/jarvis/status").json()["presence"]["state"] == "standby"


def test_unknown_tool_is_refused(client):
    resp = client.post("/v1/jarvis/agent/tool", json={"name": "shell_exec", "params": {"command": "rm -rf /"}})
    assert resp.json() == {"ok": False, "result": "Ferramenta desconhecida: shell_exec"}


def test_mac_tool_runs_and_drops_extra_params(client, monkeypatch):
    from openjarvis.core.types import ToolResult
    from openjarvis.tools.mac_control import DONE_HINT, MacOpenTool

    calls = []

    def fake_execute(self, **params):
        calls.append(params)
        return ToolResult(tool_name="mac_open", content="Aplicativo aberto: Calculator" + DONE_HINT, success=True)

    monkeypatch.setattr(MacOpenTool, "execute", fake_execute)
    resp = client.post("/v1/jarvis/agent/tool", json={"name": "mac_open", "params": {"target": "calculadora", "x": 1}})
    assert resp.json() == {"ok": True, "result": "Aplicativo aberto: Calculator"}
    assert calls == [{"target": "calculadora"}]


def test_stuck_connecting_releases_the_local_listener():
    from openjarvis.server.jarvis_routes import JarvisPresence

    now = [100.0]
    presence = JarvisPresence(clock=lambda: now[0])
    presence.report_agent(active=True, mode="listening", status="connecting")
    assert presence.agent_active
    now[0] += 60
    assert not presence.agent_active
    assert presence.snapshot()["state"] == "standby"
    presence.report_agent(active=True, mode="speaking", status="live")
    now[0] += 600
    assert presence.agent_active  # a live conversation is never timed out
