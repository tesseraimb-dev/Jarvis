"""Tests for the JARVIS presence hub and its routes."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from openjarvis.core.events import EventBus, EventType
from openjarvis.server import jarvis_routes
from openjarvis.server.jarvis_routes import (
    ERROR,
    LISTENING,
    SEARCHING,
    SPEAKING,
    STANDBY,
    THINKING,
    JarvisPresence,
    build_capabilities,
    connector_for_tool,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def hub():
    clock = FakeClock()
    bus = EventBus()
    presence = JarvisPresence(clock=clock, wall_clock=lambda: 1_700_000_000.0)
    presence.attach(bus)
    return presence, bus, clock


# ---------------------------------------------------------------------------
# Tool → connector mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "connector"),
    [
        ("web_search", "web_search"),
        ("browser_navigate", "web_search"),
        ("knowledge_search", "memory"),
        ("kg_query", "memory"),
        ("file_read", "files"),
        ("git_diff", "files"),
        ("think", "ai_engine"),
        ("text_to_speech", "voice"),
        ("agent_spawn", "automation"),
        ("shell_exec", "system"),
        ("some_mcp_tool", "connectors"),
    ],
)
def test_connector_for_tool(tool, connector):
    assert connector_for_tool(tool) == connector


def test_connector_for_empty_tool_is_none():
    assert connector_for_tool("") is None


# ---------------------------------------------------------------------------
# State derived from real bus events
# ---------------------------------------------------------------------------


def test_starts_in_standby(hub):
    presence, _bus, _clock = hub
    assert presence.snapshot()["state"] == STANDBY


def test_agent_turn_drives_thinking_and_back(hub):
    presence, bus, _clock = hub
    bus.publish(EventType.AGENT_TURN_START, {"agent": "orchestrator"})
    assert presence.snapshot()["state"] == THINKING
    bus.publish(EventType.AGENT_TURN_END, {"agent": "orchestrator"})
    assert presence.snapshot()["state"] == STANDBY


def test_search_tool_drives_searching_and_lights_connector(hub):
    presence, bus, _clock = hub
    bus.publish(EventType.AGENT_TURN_START, {})
    bus.publish(EventType.TOOL_CALL_START, {"tool": "web_search", "arguments": {}})
    snap = presence.snapshot()
    assert snap["state"] == SEARCHING
    assert snap["active_tools"] == ["web_search"]
    assert snap["active_connectors"] == ["web_search"]
    bus.publish(EventType.TOOL_CALL_END, {"tool": "web_search", "success": True})
    snap = presence.snapshot()
    assert snap["state"] == THINKING
    assert snap["active_connectors"] == []
    assert snap["recent_connectors"] == ["web_search"]


def test_non_search_tool_keeps_thinking(hub):
    presence, bus, _clock = hub
    bus.publish(EventType.TOOL_CALL_START, {"tool": "shell_exec"})
    snap = presence.snapshot()
    assert snap["state"] == THINKING
    assert snap["active_connectors"] == ["system"]


def test_failed_tool_shows_error_briefly(hub):
    presence, bus, clock = hub
    bus.publish(EventType.TOOL_CALL_START, {"tool": "file_read"})
    bus.publish(EventType.TOOL_CALL_END, {"tool": "file_read", "success": False})
    snap = presence.snapshot()
    assert snap["state"] == ERROR
    assert "file_read" in snap["error"]
    clock.now += 10
    assert presence.snapshot()["state"] == STANDBY


def test_stale_activity_expires(hub):
    presence, bus, clock = hub
    bus.publish(EventType.AGENT_TURN_START, {})
    clock.now += 600
    assert presence.snapshot()["state"] == STANDBY


def test_voice_states_take_priority(hub):
    presence, bus, _clock = hub
    bus.publish(EventType.AGENT_TURN_START, {})
    presence.report_voice_state(LISTENING)
    assert presence.snapshot()["state"] == LISTENING
    presence.report_voice_state(
        SPEAKING, response="À disposição.", envelope=[0.1, 0.9, 2.0]
    )
    snap = presence.snapshot()
    assert snap["state"] == SPEAKING
    assert snap["response"] == "À disposição."
    assert snap["speech"]["envelope"] == [0.1, 0.9, 1.0]
    presence.report_voice_state(STANDBY)
    snap = presence.snapshot()
    assert snap["state"] == THINKING  # the agent turn is still running
    assert snap["speech"] is None


def test_unknown_voice_state_rejected(hub):
    presence, _bus, _clock = hub
    with pytest.raises(ValueError):
        presence.report_voice_state(SEARCHING)


def test_voice_online_follows_heartbeat(hub):
    presence, _bus, clock = hub
    assert presence.snapshot()["voice"]["online"] is False
    presence.voice_heartbeat({"listening": True, "pid": 42, "secret": "x"})
    snap = presence.snapshot()
    assert snap["voice"]["online"] is True
    assert snap["voice"]["info"] == {"listening": True, "pid": 42}
    clock.now += 60
    assert presence.snapshot()["voice"]["online"] is False


def test_detach_stops_listening(hub):
    presence, bus, _clock = hub
    presence.detach()
    bus.publish(EventType.AGENT_TURN_START, {})
    assert presence.snapshot()["state"] == STANDBY


def test_subscribers_receive_snapshots(hub):
    presence, bus, _clock = hub

    async def scenario():
        queue = presence.subscribe()
        bus.publish(EventType.TOOL_CALL_START, {"tool": "knowledge_search"})
        item = await asyncio.wait_for(queue.get(), timeout=1)
        presence.unsubscribe(queue)
        return item

    item = asyncio.run(scenario())
    assert item["state"] == SEARCHING


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------


def test_capabilities_reflect_served_tools(monkeypatch):
    monkeypatch.setattr(jarvis_routes, "_connected_data_sources", lambda: ["imessage"])
    agent = SimpleNamespace(
        _executor=SimpleNamespace(
            _tools={"web_search": 1, "shell_exec": 1, "file_read": 1}
        )
    )
    state = SimpleNamespace(
        agent=agent,
        model="qwen3.5:9b",
        engine_name="multi",
        speech_backend=object(),
        memory_backend=None,
        agent_manager=None,
        config=None,
    )
    caps = {c["id"]: c for c in build_capabilities(state, JarvisPresence())}
    assert list(caps) == [
        "web_search",
        "memory",
        "files",
        "ai_engine",
        "voice",
        "automation",
        "system",
        "connectors",
    ]
    assert caps["web_search"]["available"] is True
    assert caps["web_search"]["tools"] == ["web_search"]
    assert caps["memory"]["available"] is False
    assert caps["files"]["available"] is True
    assert caps["ai_engine"]["available"] is True
    assert "qwen3.5:9b" in caps["ai_engine"]["detail"]
    assert caps["voice"]["available"] is True
    assert caps["automation"]["available"] is False
    assert caps["system"]["tools"] == ["shell_exec"]
    assert caps["connectors"]["detail"] == "imessage"


def test_capabilities_fall_back_to_config_tools(monkeypatch):
    monkeypatch.setattr(jarvis_routes, "_connected_data_sources", lambda: [])
    config = SimpleNamespace(
        tools=SimpleNamespace(enabled="memory_search, think"), agent_manager=None
    )
    state = SimpleNamespace(agent=None, model="", config=config)
    caps = {c["id"]: c for c in build_capabilities(state, JarvisPresence())}
    assert caps["memory"]["available"] is True
    assert caps["ai_engine"]["available"] is False
    assert caps["connectors"]["available"] is False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.server.app import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        jarvis_routes, "voice_config_path", lambda: tmp_path / "voice.json"
    )
    monkeypatch.setattr(jarvis_routes, "_connected_data_sources", lambda: [])
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["test-model"]
    app = create_app(engine, "test-model", engine_name="mock", bus=EventBus())
    return TestClient(app), app


def test_status_route(client):
    http, _app = client
    resp = http.get("/v1/jarvis/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["presence"]["state"] == STANDBY
    assert len(data["connectors"]) == 8
    assert data["model"] == "test-model"
    assert data["voice_config"]["listening_enabled"] is True


def test_bus_events_reach_status_route(client):
    http, app = client
    app.state.bus.publish(EventType.TOOL_CALL_START, {"tool": "web_search"})
    data = http.get("/v1/jarvis/status").json()
    assert data["presence"]["state"] == SEARCHING


def test_state_route_accepts_voice_states(client):
    http, _app = client
    resp = http.post("/v1/jarvis/state", json={"state": "listening"})
    assert resp.status_code == 200
    assert resp.json()["state"] == LISTENING
    bad = http.post("/v1/jarvis/state", json={"state": "dancing"})
    assert bad.status_code == 400


def test_voice_config_round_trip(client):
    http, _app = client
    resp = http.put(
        "/v1/jarvis/voice/config", json={"listening_enabled": False, "sensitivity": 0.8}
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "listening_enabled": False,
        "sensitivity": 0.8,
        "speak_replies": True,
        "follow_up": True,
    }
    assert http.get("/v1/jarvis/voice/config").json()["listening_enabled"] is False
    beat = http.post("/v1/jarvis/voice/heartbeat", json={"listening": False, "pid": 7})
    assert beat.json()["config"]["sensitivity"] == 0.8
    assert http.get("/v1/jarvis/status").json()["presence"]["voice"]["online"] is True


def test_voice_config_rejects_out_of_range(client):
    http, _app = client
    assert (
        http.put("/v1/jarvis/voice/config", json={"sensitivity": 3}).status_code == 422
    )


def test_weather_is_cached(monkeypatch):
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from openjarvis.server.app import create_app
    from openjarvis.voice import greeting

    calls = []

    def fake_fetch(settings, attempts=1, **kwargs):
        calls.append(settings.city)
        return 24.36

    monkeypatch.setattr(greeting, "fetch_temperature", fake_fetch)
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["m"]
    client = TestClient(create_app(engine, "m"))
    first = client.get("/v1/jarvis/weather").json()
    second = client.get("/v1/jarvis/weather").json()
    assert first["temperature"] == 24.4 and first["city"]
    assert second == first
    assert len(calls) == 1


def test_permissions_check_only_from_the_mac(client):
    """It opens Apple apps and shows macOS dialogs: never for remote callers."""
    http, _app = client
    resp = http.post("/v1/jarvis/permissions/check")
    assert resp.status_code == 403


def test_permissions_check_local(client, monkeypatch):
    import sys

    from openjarvis.tools import apple_apps

    http, app = client
    local = TestClient(app, client=("127.0.0.1", 50000))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(apple_apps, "check_permissions", lambda: [{"app": "Notas", "allowed": True, "detail": ""}])
    resp = local.post("/v1/jarvis/permissions/check")
    assert resp.status_code == 200
    assert resp.json()["apps"][0]["app"] == "Notas"
