"""Simple macOS actions for JARVIS: open and close apps, sites and files.

Small local models handle a few narrow tools far better than composing shell
commands, and they must never claim an action they did not perform. These
tools do one thing each and report exactly what happened.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any, List, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

# The user's browser: "navegador" and every site open in it.
DEFAULT_BROWSER = os.environ.get("JARVIS_BROWSER", "Google Chrome")


def browser_args() -> List[str]:
    """``open`` arguments for the user's browser, if it is installed."""
    for root in ("/Applications", str(Path.home() / "Applications")):
        if Path(root, f"{DEFAULT_BROWSER}.app").exists():
            return ["-a", DEFAULT_BROWSER]
    return []  # fall back to the system default browser


# Portuguese (and common) names for macOS apps -> the app's real name.
APP_ALIASES = {
    "navegador": "Google Chrome",
    "browser": "Google Chrome",
    "internet": "Google Chrome",
    "safari": "Safari",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "firefox": "Firefox",
    "calculadora": "Calculator",
    "notas": "Notes",
    "bloco de notas": "Notes",
    "calendario": "Calendar",
    "agenda": "Calendar",
    "lembretes": "Reminders",
    "musica": "Music",
    "apple music": "Music",
    "fotos": "Photos",
    "mensagens": "Messages",
    "imessage": "Messages",
    "mail": "Mail",
    "email": "Mail",
    "e-mail": "Mail",
    "correio": "Mail",
    "terminal": "Terminal",
    "finder": "Finder",
    "arquivos": "Finder",
    "ajustes": "System Settings",
    "ajustes do sistema": "System Settings",
    "configuracoes": "System Settings",
    "preferencias do sistema": "System Settings",
    "contatos": "Contacts",
    "mapas": "Maps",
    "tempo": "Weather",
    "previsao do tempo": "Weather",
    "relogio": "Clock",
    "app store": "App Store",
    "loja de apps": "App Store",
    "editor de texto": "TextEdit",
    "textedit": "TextEdit",
    "pre-visualizacao": "Preview",
    "visualizador": "Preview",
    "preview": "Preview",
    "facetime": "FaceTime",
    "whatsapp": "WhatsApp",
    "word": "Microsoft Word",
    "excel": "Microsoft Excel",
    "powerpoint": "Microsoft PowerPoint",
    "spotify": "Spotify",
    "podcasts": "Podcasts",
    "livros": "Books",
    "monitor de atividade": "Activity Monitor",
    "captura de tela": "Screenshot",
}

# Standard folders of the home directory, by their Portuguese names too.
HOME_FOLDERS = {
    "downloads": "Downloads",
    "transferencias": "Downloads",
    "documentos": "Documents",
    "documents": "Documents",
    "mesa": "Desktop",
    "area de trabalho": "Desktop",
    "desktop": "Desktop",
    "imagens": "Pictures",
    "fotos": "Pictures",
    "pictures": "Pictures",
    "musicas": "Music",
    "music": "Music",
    "filmes": "Movies",
    "videos": "Movies",
    "movies": "Movies",
    "aplicativos": "/Applications",
    "applications": "/Applications",
    "projetos": "Projetos",
    "pasta pessoal": "",
    "inicio": "",
    "home": "",
}

_URL_RE = re.compile(
    r"^(https?://\S+|www\.\S+|[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|br|org|net|io|dev|ai|gov|edu|app|me|tv)(/\S*)?)$",
    re.IGNORECASE,
)
_ARTICLES = re.compile(r"^(o|a|os|as|um|uma|meu|minha|meus|minhas)\s+", re.IGNORECASE)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip().lower()


def _clean_target(target: str) -> str:
    target = target.strip().strip("\"'“”‘’").strip()
    target = _ARTICLES.sub("", target).strip()  # "o site da X"
    target = re.sub(
        r"^(app|aplicativo|programa|site|pasta|arquivo|documento)(\s+(do|da|de))?\s+",
        "",
        target,
        flags=re.IGNORECASE,
    )
    return _ARTICLES.sub("", target).strip()


def resolve_app_name(name: str) -> str:
    """The real app name for a spoken name (``calculadora`` -> ``Calculator``)."""
    key = _plain(_clean_target(name))
    return APP_ALIASES.get(key, _clean_target(name))


def spoken_domain(text: str) -> str:
    """A site address as Whisper writes it, made typeable: no accents,
    lower case, "ponto" and spaces around dots removed ("Téssera.imb.br."
    -> "tessera.imb.br")."""
    t = _plain(text)
    t = re.sub(r"\s+ponto\s+", ".", t)
    t = re.sub(r"\s*\.\s*", ".", t)
    return t.strip(" .,;:!?\"'")


def as_url(target: str) -> Optional[str]:
    t = target.strip()
    if not t.lower().startswith("http"):
        t = spoken_domain(t)
    if not _URL_RE.match(t):
        return None
    return t if t.lower().startswith("http") else f"https://{t}"


def sites_path() -> Path:
    return Path.home() / ".openjarvis" / "sites.json"


def load_sites() -> dict:
    """The user's own sites, ``{"tessera": "https://tessera.imb.br"}``."""
    import json

    try:
        data = json.loads(sites_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {_plain(str(k)): str(v) for k, v in data.items() if str(v).startswith("http")}


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def known_site(target: str) -> Optional[str]:
    """URL of one of the user's sites named in ``target``: by its name
    ("a Téssera") or its address heard slightly wrong ("tessera.ymb.br")."""
    sites = load_sites()
    if not sites:
        return None
    said = spoken_domain(_clean_target(target))
    said = re.sub(r"^(?:https?://)?(?:www\.)?", "", said).rstrip("/")
    if not said:
        return None
    best, best_d = None, 99
    for name, url in sites.items():
        host = re.sub(r"^https?://(?:www\.)?", "", url).split("/")[0].lower()
        bare = re.sub(r"(?:\.(?:com|net|org|ai|io|app|imb))?(?:\.br)?$", "", host)
        for option in (name, host, bare):
            d = _distance(said, option)
            limit = 0 if len(option) < 5 else (1 if len(option) < 8 else 2)
            if d <= limit and d < best_d:
                best, best_d = url, d
    return best


def _run(cmd: List[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _find_app(name: str) -> Optional[str]:
    """Path of an installed app whose name contains ``name`` (Spotlight)."""
    safe = name.replace("'", "").replace('"', "")
    try:
        out = _run(
            [
                "mdfind",
                f"kMDItemContentType == 'com.apple.application-bundle' && kMDItemDisplayName == '*{safe}*'cd",
            ]
        ).stdout
    except Exception:
        return None
    apps = [line for line in out.splitlines() if line.endswith(".app")]
    apps.sort(key=lambda p: (not p.startswith(("/Applications", "/System/Applications")), len(p)))
    return apps[0] if apps else None


def name_matches(said: str, path: str) -> bool:
    """Whether every word said is a whole word of the item's name: a
    misheard word ("terrado") must not open "Desterrado.pdf"."""
    words = re.findall(r"\w+", _plain(said))
    name = set(re.findall(r"\w+", _plain(Path(path).stem)))
    return bool(words) and all(w in name for w in words)


def find_files(query: str, limit: int = 10) -> List[str]:
    """Files and folders in the home folder whose name matches ``query``."""
    home = str(Path.home())
    try:
        out = _run(["mdfind", "-onlyin", home, "-name", query], timeout=20).stdout
    except Exception:
        return []
    paths = [
        p
        for p in out.splitlines()
        if p
        and "/Library/" not in p
        and "/." not in p
        and "/node_modules/" not in p
        and not p.endswith(".app")
    ]

    def recency(p: str) -> float:
        try:
            return -os.path.getmtime(p)
        except OSError:
            return 0.0

    paths.sort(key=recency)
    return paths[:limit]


DONE_HINT = " Tarefa concluída: não chame mais ferramentas para isso; responda ao usuário em uma frase."


def _ok(tool: str, text: str) -> ToolResult:
    # Small models tend to keep calling tools after an action succeeded; say
    # plainly that the task is done.
    return ToolResult(tool_name=tool, content=text + DONE_HINT, success=True)


def _fail(tool: str, text: str) -> ToolResult:
    return ToolResult(tool_name=tool, content=text, success=False)


def _not_mac(tool: str) -> Optional[ToolResult]:
    if sys.platform != "darwin":
        return _fail(tool, "Esta ação só funciona no macOS.")
    return None


@ToolRegistry.register("mac_open")
class MacOpenTool(BaseTool):
    """Open an app, website, file or folder on the Mac."""

    tool_id = "mac_open"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="mac_open",
            description=(
                "Abre no Mac um aplicativo, site, arquivo ou pasta. Use SEMPRE "
                "que o usuário pedir para abrir algo. Exemplos de target: "
                "'navegador', 'Calculadora', 'Notas', 'youtube.com', "
                "'~/Downloads', 'relatório de vendas' (procura o documento "
                "pelo nome e abre)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "O que abrir: nome do app, endereço do site, caminho ou nome do documento.",
                    },
                    "app": {
                        "type": "string",
                        "description": "Opcional: app com que abrir o arquivo ou site (ex.: 'Google Chrome').",
                    },
                },
                "required": ["target"],
            },
            category="system",
            timeout_seconds=30.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        blocked = _not_mac("mac_open")
        if blocked:
            return blocked
        raw = str(params.get("target") or "").strip()
        if not raw:
            return _fail("mac_open", "Nada para abrir: informe o app, site ou arquivo.")
        with_app = str(params.get("app") or "").strip()
        # "a pasta Downloads no Finder", "youtube.com no Chrome"
        in_app = re.search(
            r"\s+n[oa]\s+(finder|safari|chrome|google chrome|firefox|navegador)\s*$", raw, re.IGNORECASE
        )
        if in_app:
            raw = raw[: in_app.start()].strip()
            named = in_app.group(1)
            if not with_app and _plain(named) not in {"finder", "navegador"}:
                with_app = named
        app_args = ["-a", resolve_app_name(with_app)] if with_app else []
        target = _clean_target(raw)

        # One of the user's own sites, by name or by an address heard
        # slightly wrong ("téssera.ymb.br" -> https://tessera.imb.br).
        mine = known_site(target)
        if mine:
            res = _run(["open", *(app_args or browser_args()), mine])
            if res.returncode == 0:
                return _ok("mac_open", f"Site aberto: {mine}")
            return _fail("mac_open", f"Não consegui abrir {mine}: {res.stderr.strip()}")

        # "site do g1": a website by name, never a local document.
        site = re.match(r"^(?:(?:o|a)\s+)?(?:site|p[aá]gina)\s+(?:d[oa]s?\s+|de\s+)?(?P<name>.+)$", raw.strip(), re.IGNORECASE)
        if site and not as_url(target) and not as_url(site.group("name")):
            from urllib.parse import quote_plus

            name = site.group("name").strip()
            url = f"https://duckduckgo.com/?q=!ducky+{quote_plus(name)}"
            res = _run(["open", *(app_args or browser_args()), url])
            if res.returncode == 0:
                return _ok("mac_open", f"Site aberto: {name}")
            return _fail("mac_open", f"Não consegui abrir o site {name}: {res.stderr.strip()}")

        url = as_url(target) or (as_url(site.group("name")) if site else None)
        if url:
            res = _run(["open", *(app_args or browser_args()), url])
            if res.returncode == 0:
                return _ok("mac_open", f"Site aberto: {url}")
            return _fail("mac_open", f"Não consegui abrir {url}: {res.stderr.strip()}")

        folder_key = _plain(re.sub(r"^(?:a\s+)?pasta\s+(?:d[aeo]s?\s+)?", "", raw.strip(), flags=re.IGNORECASE))
        folder_key = _plain(_clean_target(folder_key)) if folder_key else folder_key
        is_folder_request = bool(re.match(r"^(?:a\s+)?pasta\b", raw.strip(), re.IGNORECASE))
        if folder_key in HOME_FOLDERS and (is_folder_request or folder_key not in APP_ALIASES):
            sub = HOME_FOLDERS[folder_key]
            folder = Path(sub) if sub.startswith("/") else Path.home() / sub
            if folder.exists():
                res = _run(["open", *app_args, str(folder)])
                if res.returncode == 0:
                    return _ok("mac_open", f"Pasta aberta: {folder}")

        path = Path(os.path.expanduser(target))
        if target.startswith(("/", "~")) and path.exists():
            res = _run(["open", *app_args, str(path)])
            if res.returncode == 0:
                return _ok("mac_open", f"Aberto: {path}")
            return _fail("mac_open", f"Não consegui abrir {path}: {res.stderr.strip()}")

        app = resolve_app_name(target)
        if app == DEFAULT_BROWSER and not browser_args():
            res = _run(["open", "https://www.google.com"])
            if res.returncode == 0:
                return _ok("mac_open", "Navegador aberto.")
        res = _run(["open", "-a", app])
        if res.returncode == 0:
            return _ok("mac_open", f"Aplicativo aberto: {app}")
        found_app = _find_app(app)
        if found_app and name_matches(app, found_app):
            res = _run(["open", found_app])
            if res.returncode == 0:
                return _ok("mac_open", f"Aplicativo aberto: {Path(found_app).stem}")

        matches = [m for m in find_files(target, limit=10) if name_matches(target, m)][:5]
        if matches:
            res = _run(["open", *app_args, matches[0]])
            if res.returncode == 0:
                others = ""
                if len(matches) > 1:
                    others = "\nOutros resultados: " + "; ".join(matches[1:])
                return _ok("mac_open", f"Documento aberto: {matches[0]}{others}")

        return _fail(
            "mac_open",
            f"Não encontrei um app, site ou arquivo chamado '{target}'. Nada foi aberto.",
        )


@ToolRegistry.register("mac_close_app")
class MacCloseAppTool(BaseTool):
    """Quit an app on the Mac."""

    tool_id = "mac_close_app"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="mac_close_app",
            description="Fecha (encerra) um aplicativo aberto no Mac. Ex.: 'Calculadora', 'Safari'.",
            parameters={
                "type": "object",
                "properties": {
                    "app": {"type": "string", "description": "Nome do aplicativo a fechar."},
                },
                "required": ["app"],
            },
            category="system",
        )

    def execute(self, **params: Any) -> ToolResult:
        blocked = _not_mac("mac_close_app")
        if blocked:
            return blocked
        name = str(params.get("app") or "").strip()
        if not name:
            return _fail("mac_close_app", "Informe o aplicativo a fechar.")
        app = resolve_app_name(name).replace('"', "")
        running = _run(["osascript", "-e", f'application "{app}" is running'])
        if running.returncode != 0:
            return _fail("mac_close_app", f"Não encontrei o aplicativo '{app}'.")
        if running.stdout.strip() != "true":
            return _ok("mac_close_app", f"{app} já estava fechado.")
        res = _run(["osascript", "-e", f'tell application "{app}" to quit'])
        if res.returncode == 0:
            return _ok("mac_close_app", f"Aplicativo fechado: {app}")
        return _fail("mac_close_app", f"Não consegui fechar {app}: {res.stderr.strip()}")


@ToolRegistry.register("mac_find_files")
class MacFindFilesTool(BaseTool):
    """Find documents and folders by name in the user's home folder."""

    tool_id = "mac_find_files"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="mac_find_files",
            description=(
                "Procura documentos e pastas pelo nome na pasta do usuário no Mac "
                "(Spotlight). Devolve os caminhos, os mais recentes primeiro."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Parte do nome do arquivo ou pasta."},
                    "limit": {"type": "integer", "description": "Máximo de resultados (padrão 10)."},
                },
                "required": ["query"],
            },
            category="system",
        )

    def execute(self, **params: Any) -> ToolResult:
        blocked = _not_mac("mac_find_files")
        if blocked:
            return blocked
        query = str(params.get("query") or "").strip()
        if not query:
            return _fail("mac_find_files", "Informe o nome a procurar.")
        try:
            limit = max(1, min(50, int(params.get("limit") or 10)))
        except (TypeError, ValueError):
            limit = 10
        paths = find_files(query, limit=limit)
        if not paths:
            return _ok("mac_find_files", f"Nenhum arquivo ou pasta com '{query}' no nome.")
        return _ok("mac_find_files", "\n".join(paths))


__all__ = [
    "APP_ALIASES",
    "MacCloseAppTool",
    "MacFindFilesTool",
    "MacOpenTool",
    "as_url",
    "find_files",
    "resolve_app_name",
]
