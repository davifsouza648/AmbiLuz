"""Janelas no KDE com Wayland (Fase 3)."""
from __future__ import annotations

PLAYERS = {}
BROWSERS = {}
STREMIO = set()
SPOTIFY = set()
IGNORE = set()
PLAYERS_HINT = "VLC, mpv, Haruna…"


def app_label(app: str) -> str:
    return PLAYERS.get(app) or BROWSERS.get(app) or app


def list_windows() -> list:
    return []


def grab_window(window_id, target_w: int = 160):
    return None
