"""Spoken greeting when the Mac starts: name, time and the local temperature.

"Bom dia, Gabriel. Agora são 8 horas e 15 minutos. Em Londrina faz 24 graus
Celsius."

The temperature comes from Open-Meteo (https://open-meteo.com), a free
weather API that needs no key; only the city's coordinates are sent. Without
internet the greeting says so and still gives the time.

Settings live in ``~/.openjarvis/jarvis_greeting.json``.
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


@dataclass
class GreetingSettings:
    name: str = "Gabriel"
    city: str = "Londrina"
    latitude: float = -23.3045
    longitude: float = -51.1696
    timezone: str = "America/Sao_Paulo"
    open_app: bool = True

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "GreetingSettings":
        path = path or settings_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self, path: Optional[Path] = None) -> None:
        path = path or settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


def settings_path() -> Path:
    return Path.home() / ".openjarvis" / "jarvis_greeting.json"


def daypart(hour: int) -> str:
    if 5 <= hour < 12:
        return "Bom dia"
    if 12 <= hour < 18:
        return "Boa tarde"
    return "Boa noite"


def spoken_time(now: datetime) -> str:
    h, m = now.hour, now.minute
    hours = "1 hora" if h == 1 else f"{h} horas"
    if m == 0:
        return f"Agora são {hours} em ponto" if h != 1 else "Agora é 1 hora em ponto"
    minutes = "1 minuto" if m == 1 else f"{m} minutos"
    verb = "é" if h == 1 else "são"
    return f"Agora {verb} {hours} e {minutes}"


def compose_greeting(settings: GreetingSettings, now: datetime, temperature: Optional[float]) -> str:
    parts = [f"{daypart(now.hour)}, {settings.name}.", f"{spoken_time(now)}."]
    if temperature is None:
        parts.append(f"Não consegui obter a temperatura de {settings.city} agora.")
    else:
        degrees = int(round(temperature))
        unit = "grau" if abs(degrees) == 1 else "graus"
        parts.append(f"Em {settings.city} faz {degrees} {unit} Celsius.")
    return " ".join(parts)


def fetch_temperature(
    settings: GreetingSettings,
    *,
    attempts: int = 6,
    wait: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Optional[float]:
    """Current temperature in °C, retrying while the network comes up."""
    import httpx

    params = {
        "latitude": settings.latitude,
        "longitude": settings.longitude,
        "current": "temperature_2m",
        "timezone": settings.timezone,
    }
    for attempt in range(attempts):
        try:
            resp = httpx.get(OPEN_METEO_URL, params=params, timeout=6.0)
            resp.raise_for_status()
            return float(resp.json()["current"]["temperature_2m"])
        except Exception as exc:  # network not ready yet, or service down
            logger.info("Temperatura indisponível (tentativa %d): %s", attempt + 1, exc)
            if attempt + 1 < attempts:
                sleep(wait)
    return None


def wait_for_server(url: str, timeout: float = 240.0, sleep: Callable[[float], None] = time.sleep) -> bool:
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/health", timeout=3.0).status_code == 200:
                return True
        except Exception:
            pass
        sleep(2.0)
    return False


def speak(url: str, text: str) -> bool:
    """Synthesize with the server's voice, show it on the core and play it."""
    import httpx

    from openjarvis.voice.service import wav_envelope

    try:
        resp = httpx.post(f"{url}/v1/speech/synthesize", json={"text": text}, timeout=60.0)
        resp.raise_for_status()
        audio = resp.content
    except Exception as exc:
        logger.warning("Síntese de voz falhou: %s", exc)
        return False
    try:
        httpx.post(
            f"{url}/v1/jarvis/state",
            json={
                "state": "speaking",
                "response": text,
                "envelope": wav_envelope(audio),
                "envelope_interval_ms": 50,
            },
            timeout=3.0,
        )
    except Exception:
        pass
    with tempfile.NamedTemporaryFile(suffix=".wav", prefix="jarvis-greeting-", delete=True) as fh:
        fh.write(audio)
        fh.flush()
        subprocess.run(["afplay", fh.name], check=False)
    try:
        httpx.post(f"{url}/v1/jarvis/state", json={"state": "standby", "response": text}, timeout=3.0)
    except Exception:
        pass
    return True


def run_greeting(url: str, settings: Optional[GreetingSettings] = None, *, open_app: Optional[bool] = None) -> str:
    """Wait for JARVIS, open the app, then say the greeting. Returns the text."""
    settings = settings or GreetingSettings.load()
    # Wait for the server first: an app opened before it is up starts its own.
    if not wait_for_server(url):
        logger.warning("Servidor do JARVIS não respondeu; saudação cancelada.")
        return ""
    if settings.open_app if open_app is None else open_app:
        subprocess.run(["open", "-a", "OpenJarvis"], check=False)
    temperature = fetch_temperature(settings)
    from zoneinfo import ZoneInfo

    text = compose_greeting(settings, datetime.now(ZoneInfo(settings.timezone)), temperature)
    logger.info("Saudação: %s", text)
    # Give the window a moment to show the core before it speaks.
    time.sleep(3.0)
    speak(url, text)
    return text


__all__ = [
    "GreetingSettings",
    "compose_greeting",
    "daypart",
    "fetch_temperature",
    "run_greeting",
    "spoken_time",
]
