"""JARVIS macOS actions: name resolution and honest results."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from openjarvis.tools import mac_control
from openjarvis.tools.mac_control import (
    MacCloseAppTool,
    MacOpenTool,
    as_url,
    resolve_app_name,
)


@pytest.mark.parametrize(
    ("spoken", "app"),
    [
        ("navegador", "Google Chrome"),
        ("o navegador", "Google Chrome"),
        ("Calculadora", "Calculator"),
        ("a calculadora", "Calculator"),
        ("Calendário", "Calendar"),
        ("app do WhatsApp", "WhatsApp"),
        ("Ajustes do Sistema", "System Settings"),
        ("Pixelmator Pro", "Pixelmator Pro"),
    ],
)
def test_resolve_app_name(spoken, app):
    assert resolve_app_name(spoken) == app


def test_urls():
    assert as_url("youtube.com") == "https://youtube.com"
    assert as_url("https://g1.globo.com/x") == "https://g1.globo.com/x"
    assert as_url("www.uol.com.br") == "https://www.uol.com.br"
    assert as_url("Calculadora") is None
    assert as_url("relatório de vendas") is None


class _Recorder:
    def __init__(self, results):
        self.calls = []
        self.results = list(results)

    def __call__(self, cmd, timeout=15.0):
        self.calls.append(cmd)
        code, out = self.results.pop(0) if self.results else (0, "")
        return SimpleNamespace(returncode=code, stdout=out, stderr="")


@pytest.fixture
def on_mac(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")


def test_open_app_by_portuguese_name(monkeypatch, on_mac):
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    result = MacOpenTool().execute(target="a Calculadora")
    assert result.success
    assert rec.calls == [["open", "-a", "Calculator"]]


def test_open_site_in_chrome(monkeypatch, on_mac):
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    monkeypatch.setattr(mac_control, "browser_args", lambda: ["-a", "Google Chrome"])
    assert MacOpenTool().execute(target="youtube.com").success
    assert rec.calls == [["open", "-a", "Google Chrome", "https://youtube.com"]]


def test_open_site_without_chrome_uses_the_default_browser(monkeypatch, on_mac):
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    monkeypatch.setattr(mac_control, "browser_args", lambda: [])
    assert MacOpenTool().execute(target="youtube.com").success
    assert rec.calls == [["open", "https://youtube.com"]]


def test_navegador_opens_chrome(monkeypatch, on_mac):
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    monkeypatch.setattr(mac_control, "browser_args", lambda: ["-a", "Google Chrome"])
    assert MacOpenTool().execute(target="o navegador").success
    assert rec.calls == [["open", "-a", "Google Chrome"]]


def test_site_by_name_opens_the_web(monkeypatch, on_mac):
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    result = MacOpenTool().execute(target="o site do g1")
    assert result.success
    assert rec.calls[0][0] == "open" and rec.calls[0][-1].startswith("https://duckduckgo.com/?q=!ducky+g1")


def test_open_document_by_name(monkeypatch, on_mac, tmp_path):
    doc = tmp_path / "relatorio vendas.pdf"
    doc.write_text("x")
    rec = _Recorder([(1, ""), (0, ""), (0, f"{doc}\n"), (0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    result = MacOpenTool().execute(target="relatorio vendas")
    assert result.success
    assert str(doc) in result.content
    assert rec.calls[-1] == ["open", str(doc)]


def test_nothing_found_is_reported_as_failure(monkeypatch, on_mac):
    rec = _Recorder([(1, ""), (0, ""), (0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    result = MacOpenTool().execute(target="coisa inexistente")
    assert not result.success
    assert "Nada foi aberto" in result.content


def test_close_app(monkeypatch, on_mac):
    rec = _Recorder([(0, "true\n"), (0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    result = MacCloseAppTool().execute(app="calculadora")
    assert result.success
    assert rec.calls[-1] == ["osascript", "-e", 'tell application "Calculator" to quit']


def test_refuses_off_mac(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert not MacOpenTool().execute(target="Notas").success


def test_open_home_folder_by_portuguese_name(monkeypatch, on_mac, tmp_path):
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setattr(mac_control.Path, "home", classmethod(lambda cls: tmp_path))
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    result = MacOpenTool().execute(target="a pasta Downloads")
    assert result.success
    assert rec.calls == [["open", str(tmp_path / "Downloads")]]


def test_fotos_still_means_the_photos_app(monkeypatch, on_mac):
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    assert MacOpenTool().execute(target="Fotos").success
    assert rec.calls == [["open", "-a", "Photos"]]


def test_in_app_suffix(monkeypatch, on_mac, tmp_path):
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setattr(mac_control.Path, "home", classmethod(lambda cls: tmp_path))
    rec = _Recorder([(0, ""), (0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    assert MacOpenTool().execute(target="a pasta Downloads no Finder").success
    assert MacOpenTool().execute(target="youtube.com no Chrome").success
    assert rec.calls == [
        ["open", str(tmp_path / "Downloads")],
        ["open", "-a", "Google Chrome", "https://youtube.com"],
    ]


@pytest.fixture
def my_sites(monkeypatch, tmp_path):
    import json

    path = tmp_path / "sites.json"
    path.write_text(json.dumps({"Téssera": "https://tessera.imb.br"}), encoding="utf-8")
    monkeypatch.setattr(mac_control, "sites_path", lambda: path)


def test_spoken_addresses_become_urls():
    assert as_url("Téssera.imb.br.") == "https://tessera.imb.br"
    assert as_url("tessera ponto imb ponto br") == "https://tessera.imb.br"


@pytest.mark.parametrize("said", ["téssera.ymb.br", "tesera.imb.br", "a Téssera", "site da téssera", "o site da Téssera", "tessera.imb.br"])
def test_known_site_by_name_or_address_heard_wrong(my_sites, said):
    assert mac_control.known_site(said) == "https://tessera.imb.br"


@pytest.mark.parametrize("said", ["terrado", "google", "g1.globo.com", ""])
def test_unknown_names_are_not_my_site(my_sites, said):
    assert mac_control.known_site(said) is None


def test_site_by_address_is_opened_not_searched(monkeypatch, on_mac):
    # "Entra no site téssera.imb.br" must open the address, not a search.
    monkeypatch.setattr(mac_control, "load_sites", lambda: {})
    rec = _Recorder([(0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    monkeypatch.setattr(mac_control, "browser_args", lambda: ["-a", "Google Chrome"])
    assert MacOpenTool().execute(target="site téssera.imb.br").success
    assert rec.calls == [["open", "-a", "Google Chrome", "https://tessera.imb.br"]]


def test_misheard_word_does_not_open_a_random_file(monkeypatch, on_mac):
    monkeypatch.setattr(mac_control, "load_sites", lambda: {})
    rec = _Recorder([(1, "")])  # "open -a terrado" fails
    monkeypatch.setattr(mac_control, "_run", rec)
    monkeypatch.setattr(mac_control, "_find_app", lambda name: "/Applications/Desterrado Pro.app")
    monkeypatch.setattr(mac_control, "find_files", lambda q, limit=10: ["/Users/x/Desterrado.pdf"])
    result = MacOpenTool().execute(target="o terrado")
    assert not result.success
    assert len(rec.calls) == 1


def test_document_with_the_spoken_name_still_opens(monkeypatch, on_mac):
    monkeypatch.setattr(mac_control, "load_sites", lambda: {})
    rec = _Recorder([(1, ""), (0, "")])
    monkeypatch.setattr(mac_control, "_run", rec)
    monkeypatch.setattr(mac_control, "_find_app", lambda name: None)
    monkeypatch.setattr(mac_control, "find_files", lambda q, limit=10: ["/Users/x/Relatório de Vendas 2026.xlsx"])
    assert MacOpenTool().execute(target="relatório de vendas").success
    assert rec.calls[-1] == ["open", "/Users/x/Relatório de Vendas 2026.xlsx"]


def test_site_heard_without_its_ending(monkeypatch, tmp_path):
    import json

    path = tmp_path / "sites.json"
    path.write_text(json.dumps({"crm": "https://crm.somosdono.ai/empresas/x"}), encoding="utf-8")
    monkeypatch.setattr(mac_control, "sites_path", lambda: path)
    assert mac_control.known_site("crm.somosdono") == "https://crm.somosdono.ai/empresas/x"
    assert mac_control.known_site("crm") == "https://crm.somosdono.ai/empresas/x"
    assert mac_control.known_site("somos") is None
