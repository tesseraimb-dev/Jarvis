"""``jarvis remote`` — commands from the iPhone (token for the remote route)."""

from __future__ import annotations

import click


@click.group()
def remote() -> None:
    """Comandos vindos do iPhone (Atalhos da Siri, ponte de ligação)."""


@remote.command()
def token() -> None:
    """Cria (ou mostra) o token da rota /v1/jarvis/remote/command."""
    from openjarvis.server.remote_routes import create_token, token_path

    value = create_token()
    click.echo(value)
    click.echo(f"Guardado em {token_path()} (só a sua conta lê). Use no Atalho como: Authorization: Bearer <token>", err=True)


@remote.command()
def off() -> None:
    """Desliga os comandos remotos (apaga o token)."""
    from openjarvis.server.remote_routes import token_path

    path = token_path()
    if path.exists():
        path.unlink()
    click.echo("Comandos remotos desligados.")
