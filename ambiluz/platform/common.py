"""Tipos trocados entre o app e o código de cada sistema."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Window:
    id: object          # o que grab_window() recebe
    app: str
    title: str
    x: float
    y: float
    w: float
    h: float
    fullscreen: bool = False


@dataclass
class Track:
    id: str
    name: str
    artist: str
    artwork: str
    palette: list = field(default_factory=list)   # [(matiz na tela, saturação)], a mais presente primeiro
