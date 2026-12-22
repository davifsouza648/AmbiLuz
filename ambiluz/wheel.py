"""Matemática da roda de cores: matiz em volta (vermelho à direita, sentido anti-horário) e
saturação do centro (branco) para a borda. Coordenadas em relação ao centro, com y para baixo."""
from __future__ import annotations

import math

import numpy as np

REACH = 1.04   # um clique um pouco fora da borda ainda conta


def _hsv_rgb(h, s):
    """h e s em arrays 0..1, valor 1 -> r, g, b."""
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = 1 - s, 1 - f * s, 1 - (1 - f) * s
    one = np.ones_like(h)
    r = np.choose(i, [one, q, p, p, t, one])
    g = np.choose(i, [t, one, one, q, p, p])
    b = np.choose(i, [p, p, t, one, one, q])
    return r, g, b


def pixels(n: int) -> np.ndarray:
    """A roda com n pixels de diâmetro: RGBA uint8 (n, n, 4), com a transparência já multiplicada."""
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32) + 0.5
    dx, dy = (xx - n / 2) / (n / 2), (n / 2 - yy) / (n / 2)
    r = np.hypot(dx, dy)
    h = (np.degrees(np.arctan2(dy, dx)) % 360) / 360
    rgb = np.stack(_hsv_rgb(h, np.clip(r, 0, 1)), axis=-1)
    alpha = np.clip((1 - r) * n / 2 + 0.5, 0, 1)[..., None]  # borda suave
    return (np.concatenate([rgb * alpha, alpha], axis=-1) * 255 + 0.5).astype(np.uint8)


def pick(dx: float, dy: float, radius: float, clamp: bool = False):
    """(matiz, saturação) no ponto; fora da roda, None (ou a borda, se clamp)."""
    r = math.hypot(dx, dy) / radius
    if r > REACH and not clamp:
        return None
    return math.degrees(math.atan2(-dy, dx)) % 360, min(1.0, r)


def place(h: float, s: float, radius: float) -> tuple[float, float]:
    """O ponto (dx, dy) de uma cor: o inverso de pick()."""
    return math.cos(math.radians(h)) * s * radius, -math.sin(math.radians(h)) * s * radius
