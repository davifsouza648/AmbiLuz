"""O app do Spotify no Linux, por MPRIS (Fase 4)."""
from __future__ import annotations

APP = "spotify"


def now_playing():
    return "closed", None


def download(url):
    raise NotImplementedError


def decode_image(data, size=48):
    raise NotImplementedError
