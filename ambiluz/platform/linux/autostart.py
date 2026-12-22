"""Atalhos do AmbiLuz: o do menu de aplicativos e o "Abrir ao iniciar o sistema"."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .bus import APP_ID


def _path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    return (Path(base) if base.startswith("/") else Path.home() / ".config") / "autostart" / f"{APP_ID}.desktop"


def quote(arg: str) -> str:
    """Um argumento do Exec=, pelas regras da especificação de arquivos .desktop."""
    for c in '\\"`$':
        arg = arg.replace(c, "\\" + c)
    return '"' + arg.replace("\\", "\\\\").replace("%", "%%") + '"'


def command() -> list[str]:
    """Como abrir o app: pelo atalho instalado ou, no desenvolvimento, por este Python."""
    launcher = os.environ.get("AMBILUZ_LAUNCHER")
    if launcher:
        return [launcher]
    return [sys.executable, str(Path(__file__).resolve().parents[3] / "app_linux.py")]


def enabled() -> bool:
    return _path().exists()


def set_enabled(on: bool):
    path = _path()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(entry(command(), "--segundo-plano") + "X-KDE-autostart-after=panel\n", encoding="utf-8")


def entry(argv, options="") -> str:
    line = " ".join([*(quote(a) for a in argv), *options.split()])
    return ("[Desktop Entry]\nType=Application\nName=AmbiLuz\n"
            "Comment=Lâmpadas na cor do vídeo e no ritmo do Spotify\n"
            f"Exec={line}\nIcon={APP_ID}\nTerminal=false\nStartupWMClass={APP_ID}\n")


def menu_entry(launcher: str) -> str:
    return entry([launcher]) + "Categories=Utility;\nKeywords=lâmpada;luz;ambilight;tuya;wiz;\n"


if __name__ == "__main__":   # usado pelo install-linux.sh: escreve o atalho do menu
    sys.stdout.write(menu_entry(sys.argv[1]))
