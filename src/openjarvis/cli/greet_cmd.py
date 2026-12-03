"""``jarvis greet`` — spoken greeting with time and temperature at login."""

from __future__ import annotations

import logging
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import click

LAUNCH_AGENT_LABEL = "com.jarvis.greeting"


def _launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"


def greeting_plist(program: list[str], log_dir: Path, project_dir: Path) -> dict:
    """Runs once per login (no KeepAlive)."""
    return {
        "Label": LAUNCH_AGENT_LABEL,
        "ProgramArguments": program,
        "WorkingDirectory": str(project_dir),
        "RunAtLoad": True,
        "ProcessType": "Interactive",
        "StandardOutPath": str(log_dir / "jarvis-greeting.log"),
        "StandardErrorPath": str(log_dir / "jarvis-greeting.log"),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
    }


@click.group(invoke_without_command=True)
@click.option("--url", default="http://127.0.0.1:8000", help="Servidor do JARVIS.")
@click.option("--no-open", is_flag=True, help="Não abrir o app antes de falar.")
@click.pass_context
def greet(ctx: click.Context, url: str, no_open: bool) -> None:
    """Saudação falada: bom dia, horário e temperatura da cidade."""
    if ctx.invoked_subcommand is not None:
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    from openjarvis.voice.greeting import run_greeting

    text = run_greeting(url, open_app=False if no_open else None)
    if text:
        click.echo(text)
    else:
        click.echo("Saudação não feita: o servidor do JARVIS não respondeu.", err=True)
        sys.exit(1)


@greet.command()
@click.option("--name", default=None, help="Seu nome (padrão: Gabriel).")
@click.option("--city", default=None, help="Cidade (padrão: Londrina).")
def install(name: str | None, city: str | None) -> None:
    """Falar a saudação a cada login no macOS."""
    from openjarvis.voice.greeting import GreetingSettings

    if sys.platform != "darwin":
        click.echo("Disponível só no macOS.", err=True)
        sys.exit(1)
    settings = GreetingSettings.load()
    if name:
        settings.name = name
    if city:
        settings.city = city
    settings.save()
    log_dir = Path.home() / ".openjarvis"
    log_dir.mkdir(parents=True, exist_ok=True)
    program = [sys.executable, "-m", "openjarvis.cli", "greet"]
    plist_path = _launch_agent_path()
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    with open(plist_path, "wb") as fh:
        plistlib.dump(greeting_plist(program, log_dir, Path.cwd()), fh)
    click.echo(f"Saudação instalada ({plist_path}). Ela toca a cada login.")


@greet.command()
def uninstall() -> None:
    """Parar de falar a saudação no login."""
    plist_path = _launch_agent_path()
    if not plist_path.exists():
        click.echo("A saudação não estava instalada.")
        return
    subprocess.run(
        ["launchctl", "bootout", f"gui/{os.getuid()}", str(plist_path)],
        capture_output=True,
    )
    plist_path.unlink()
    click.echo("Saudação removida.")
