"""``jarvis serve`` honours ``security.enforce_tool_confirmation``.

The HTTP chat path cannot ask the user, so tools marked
``requires_confirmation`` (``shell_exec``, ``git_commit``, ``agent_kill``)
fail closed by default. Setting ``enforce_tool_confirmation = false`` opts in
to auto-approving them on the served agent.
"""

from __future__ import annotations

import importlib
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

serve_mod = importlib.import_module("openjarvis.cli.serve")


def _serve_agent(monkeypatch, *, enforce: bool):
    from openjarvis.agents.orchestrator import OrchestratorAgent
    from openjarvis.core.config import JarvisConfig
    from openjarvis.core.registry import AgentRegistry

    if not AgentRegistry.contains("orchestrator"):
        AgentRegistry.register_value("orchestrator", OrchestratorAgent)

    config = JarvisConfig()
    config.server.host = "127.0.0.1"
    config.server.port = 8124
    config.intelligence.default_model = "test-model"
    config.telemetry.enabled = False
    config.agent_manager.enabled = False
    config.sessions.enabled = False
    config.channel.enabled = False
    config.skills.enabled = False
    config.agent.context_from_memory = False
    config.security.enforce_tool_confirmation = enforce

    engine = MagicMock()
    engine.list_models.return_value = ["test-model"]
    engine.health.return_value = True
    engine.engine_id = "mock"
    monkeypatch.setattr(serve_mod, "load_config", lambda *a, **k: config)
    monkeypatch.setattr(serve_mod, "get_engine", lambda *a, **k: ("mock", engine))
    monkeypatch.setattr(serve_mod, "discover_engines", lambda *a, **k: {})
    monkeypatch.setattr(serve_mod, "discover_models", lambda *a, **k: {})

    sec = MagicMock()
    sec.engine = engine
    sec.capability_policy = None
    sec.audit_logger = None
    sec.rate_limiter = None
    monkeypatch.setattr("openjarvis.security.setup_security", lambda *a, **k: sec)

    captured: dict = {}

    def _capture_create_app(*args, **kwargs):
        captured["agent"] = kwargs.get("agent")
        return MagicMock(name="app")

    with (
        patch("openjarvis.server.app.create_app", side_effect=_capture_create_app),
        patch("openjarvis.server.daemon.run_server", lambda *a, **k: None),
    ):
        result = CliRunner().invoke(
            cli, ["serve", "--agent", "orchestrator"], catch_exceptions=False
        )
    assert result.exit_code == 0, result.output
    agent = captured.get("agent")
    assert agent is not None, result.output
    return agent


def test_serve_keeps_confirmation_tools_closed_by_default(monkeypatch):
    agent = _serve_agent(monkeypatch, enforce=True)
    assert agent._executor._confirm_callback is None
    assert agent._executor._interactive is False


def test_serve_auto_approves_when_confirmation_not_enforced(monkeypatch):
    agent = _serve_agent(monkeypatch, enforce=False)
    assert agent._executor._interactive is True
    assert agent._executor._confirm_callback("Allow shell_exec?") is True
