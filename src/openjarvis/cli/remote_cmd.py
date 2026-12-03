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


def _tailscale_url() -> str:
    """https://<this Mac>.<tailnet>.ts.net, from the Tailscale app."""
    import json
    import subprocess

    out = subprocess.run(
        ["/Applications/Tailscale.app/Contents/MacOS/Tailscale", "status", "--json"],
        capture_output=True,
        text=True,
        timeout=15,
    ).stdout
    name = json.loads(out)["Self"]["DNSName"].rstrip(".")
    return f"https://{name}"


@remote.command()
@click.option("--falar-no-mac", is_flag=True, help="O Mac também fala a resposta.")
def shortcut(falar_no_mac: bool) -> None:
    """Gera o Atalho da Siri "Jarvis" assinado e salva no iCloud Drive."""
    import subprocess
    import tempfile
    from pathlib import Path

    from openjarvis.server.remote_routes import create_token
    from openjarvis.voice.ios_shortcut import build_shortcut

    url = _tailscale_url() + "/v1/jarvis/remote/command"
    data = build_shortcut(url, create_token(), speak_on_mac=falar_no_mac)
    icloud = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    target_dir = icloud if icloud.is_dir() else Path.home() / "Desktop"
    target = target_dir / "Jarvis.shortcut"
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "Jarvis.shortcut"
        raw.write_bytes(data)
        res = subprocess.run(
            ["shortcuts", "sign", "--mode", "anyone", "--input", str(raw), "--output", str(target)],
            capture_output=True,
            text=True,
            timeout=120,
        )
    if res.returncode != 0:
        raise click.ClickException(f"A assinatura do atalho falhou: {res.stderr.strip() or res.stdout.strip()}")
    target.chmod(0o600)
    click.echo(f"Atalho salvo em {target}")
    click.echo(f"Endereço: {url}")
