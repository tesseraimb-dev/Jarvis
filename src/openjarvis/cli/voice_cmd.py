"""``jarvis voice`` — the JARVIS wake-word voice service."""

from __future__ import annotations

import logging
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import click

LAUNCH_AGENT_LABEL = "com.jarvis.voice"


def _launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"


def _default_url() -> str:
    try:
        from openjarvis.core.config import load_config

        cfg = load_config()
        host = (
            cfg.server.host
            if cfg.server.host not in ("0.0.0.0", "::", "")
            else "127.0.0.1"
        )
        return f"http://{host}:{cfg.server.port}"
    except Exception:  # noqa: BLE001
        return "http://127.0.0.1:8000"


def launch_agent_plist(program: list[str], log_dir: Path, project_dir: Path) -> dict:
    """LaunchAgent definition that keeps the voice service running."""
    return {
        "Label": LAUNCH_AGENT_LABEL,
        "ProgramArguments": program,
        "WorkingDirectory": str(project_dir),
        "RunAtLoad": True,
        # Restart after a crash, not after a clean exit (another instance
        # was already running).
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 10,
        "ProcessType": "Interactive",
        "StandardOutPath": str(log_dir / "jarvis-voice.log"),
        "StandardErrorPath": str(log_dir / "jarvis-voice.log"),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
    }


@click.group(invoke_without_command=True)
@click.pass_context
def voice(ctx: click.Context) -> None:
    """Serviço de voz do JARVIS (palavra de ativação "Jarvis")."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(run)


@voice.command()
@click.option(
    "--url",
    default=None,
    help="Endereço do servidor do Jarvis (padrão: o da configuração).",
)
@click.option(
    "--model",
    "stt_model",
    default=None,
    help="Modelo Whisper local (tiny, base, small...).",
)
@click.option("--language", default="pt", show_default=True, help="Idioma da fala.")
@click.option("--verbose", is_flag=True, help="Registro detalhado.")
def run(url: str | None, stt_model: str | None, language: str, verbose: bool) -> None:
    """Ouvir "Jarvis" e responder por voz (fica rodando até ser encerrado)."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        # Imports may have configured logging already; the service's own
        # timings (activation, transcription, reply, speech) must show.
        force=True,
    )
    logging.getLogger("openjarvis").setLevel(logging.DEBUG if verbose else logging.INFO)
    from openjarvis.core.config import DEFAULT_CONFIG_DIR, load_config
    from openjarvis.voice.service import InstanceLock, VoiceService, default_cache_dir

    lock = InstanceLock(Path(DEFAULT_CONFIG_DIR) / "voice.lock")
    if not lock.acquire():
        click.echo("O serviço de voz do JARVIS já está rodando.")
        return
    try:
        model = stt_model
        if not model:
            try:
                model = load_config().speech.model or "base"
            except Exception:  # noqa: BLE001
                model = "base"
        service = VoiceService(
            url or _default_url(),
            api_key=os.environ.get("OPENJARVIS_API_KEY", ""),
            stt_model=model,
            language=language,
            cache_dir=default_cache_dir(),
        )
        code = service.run()
    finally:
        lock.release()
    if code:
        sys.exit(code)


@voice.command()
@click.option("--url", default=None, help="Endereço do servidor do Jarvis.")
def status(url: str | None) -> None:
    """Mostrar se o serviço de voz está ativo."""
    import httpx

    target = url or _default_url()
    try:
        data = httpx.get(f"{target}/v1/jarvis/status", timeout=5).json()
    except Exception as exc:  # noqa: BLE001
        click.echo(f"Servidor do Jarvis indisponível em {target}: {exc}")
        sys.exit(1)
    voice_info = data.get("presence", {}).get("voice", {})
    config = data.get("voice_config", {})
    click.echo(
        f"Serviço de voz: {'ativo' if voice_info.get('online') else 'desligado'}"
    )
    click.echo(
        'Escuta da palavra "Jarvis": '
        + ("ligada" if config.get("listening_enabled") else "pausada")
    )
    click.echo(f"Sensibilidade: {config.get('sensitivity')}")
    info = voice_info.get("info") or {}
    if info.get("device"):
        click.echo(f"Microfone: {info['device']}")
    if info.get("detail"):
        click.echo(f"Aviso: {info['detail']}")
    agent = _launch_agent_path()
    click.echo(
        "Iniciar com o macOS (LaunchAgent): "
        + ("instalado" if agent.exists() else "não instalado")
    )


@voice.command()
def install() -> None:
    """Iniciar o serviço de voz junto com o macOS (LaunchAgent do usuário)."""
    if sys.platform != "darwin":
        click.echo("Disponível apenas no macOS.")
        sys.exit(1)
    from openjarvis.core.config import DEFAULT_CONFIG_DIR

    jarvis_bin = Path(sys.executable).with_name("jarvis")
    program = (
        [str(jarvis_bin), "voice", "run"]
        if jarvis_bin.exists()
        else [sys.executable, "-m", "openjarvis.cli", "voice", "run"]
    )
    log_dir = Path(DEFAULT_CONFIG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)
    plist_path = _launch_agent_path()
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    with open(plist_path, "wb") as fh:
        plistlib.dump(launch_agent_plist(program, log_dir, Path.cwd()), fh)
    uid = os.getuid()
    subprocess.run(
        ["launchctl", "bootout", f"gui/{uid}", str(plist_path)], capture_output=True
    )
    result = subprocess.run(
        ["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        click.echo(
            f"LaunchAgent gravado em {plist_path}, mas o launchctl recusou: "
            f"{result.stderr.strip()}"
        )
        sys.exit(1)
    click.echo(
        f"Serviço de voz instalado ({plist_path}). Ele inicia agora e a cada login."
    )
    click.echo("Se o macOS pedir acesso ao microfone, clique em Permitir.")


@voice.command()
def uninstall() -> None:
    """Remover o início automático do serviço de voz."""
    plist_path = _launch_agent_path()
    if not plist_path.exists():
        click.echo("O serviço de voz não estava instalado.")
        return
    subprocess.run(
        ["launchctl", "bootout", f"gui/{os.getuid()}", str(plist_path)],
        capture_output=True,
    )
    plist_path.unlink()
    click.echo("Início automático do serviço de voz removido.")
