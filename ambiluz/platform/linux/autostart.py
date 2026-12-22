""""Abrir ao iniciar o sistema": o atalho em ~/.config/autostart."""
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
    path.write_text("[Desktop Entry]\nType=Application\nName=AmbiLuz\n"
                    f"Exec={' '.join(quote(a) for a in command())} --segundo-plano\n"
                    f"Icon={APP_ID}\nX-KDE-autostart-after=panel\n", encoding="utf-8")
