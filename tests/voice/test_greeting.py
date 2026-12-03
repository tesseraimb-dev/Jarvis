"""Login greeting: wording, time in words and the temperature lookup."""

from __future__ import annotations

from datetime import datetime

import httpx

from openjarvis.voice import greeting
from openjarvis.voice.greeting import GreetingSettings, compose_greeting, daypart, spoken_time


def test_daypart():
    assert daypart(6) == "Bom dia"
    assert daypart(13) == "Boa tarde"
    assert daypart(20) == "Boa noite"
    assert daypart(2) == "Boa noite"


def test_spoken_time():
    assert spoken_time(datetime(2026, 12, 3, 8, 15)) == "Agora são 8 horas e 15 minutos"
    assert spoken_time(datetime(2026, 12, 3, 1, 1)) == "Agora é 1 hora e 1 minuto"
    assert spoken_time(datetime(2026, 12, 3, 9, 0)) == "Agora são 9 horas em ponto"


def test_compose_with_and_without_temperature():
    s = GreetingSettings()
    morning = datetime(2026, 12, 3, 8, 15)
    assert compose_greeting(s, morning, 23.6) == (
        "Bom dia, Gabriel. Agora são 8 horas e 15 minutos. Em Londrina faz 24 graus Celsius."
    )
    assert "Não consegui obter a temperatura de Londrina" in compose_greeting(s, morning, None)


def test_fetch_temperature_reads_open_meteo(monkeypatch):
    seen = {}

    def fake_get(url, params=None, timeout=None):
        seen.update(params)
        return httpx.Response(200, json={"current": {"temperature_2m": 27.4}}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    assert greeting.fetch_temperature(GreetingSettings()) == 27.4
    assert seen["current"] == "temperature_2m"
    assert round(seen["latitude"], 1) == -23.3


def test_fetch_temperature_gives_up_offline(monkeypatch):
    def offline(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", offline)
    assert greeting.fetch_temperature(GreetingSettings(), attempts=2, sleep=lambda s: None) is None


def test_settings_round_trip(tmp_path):
    path = tmp_path / "g.json"
    GreetingSettings(name="Ana", city="Curitiba").save(path)
    loaded = GreetingSettings.load(path)
    assert (loaded.name, loaded.city) == ("Ana", "Curitiba")
