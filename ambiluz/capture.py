"""Encontra a janela do vídeo e, dentro dela, o player.

No navegador, a janela conta em tela cheia ou em qualquer tamanho, desde que a aba seja
a página de um vídeo. Fora da tela cheia, VideoRegion acha o player pela parte da janela
que se mexe e recorta só ela, para a página em volta (miniaturas, comentários) não
contaminar a cor."""
from __future__ import annotations

import math
import re

import numpy as np

from .platform import backend

_win = backend("windows")
list_windows, grab_window, app_label = _win.list_windows, _win.grab_window, _win.app_label
covered, can_grab = _win.covered, _win.can_grab
capture_state, prepare_capture = _win.capture_state, _win.prepare_capture
PLAYERS, BROWSERS, STREMIO, IGNORE = _win.PLAYERS, _win.BROWSERS, _win.STREMIO, _win.IGNORE

MIN_W, MIN_H = 400, 300

# sites de vídeo: em tela cheia basta o nome no título; em janela, precisa ser a página de um vídeo
VIDEO_SITES = ("YouTube", "Netflix", "Prime Video", "Disney+", "Max", "HBO", "Globoplay", "Twitch",
               "Crunchyroll", "Apple TV", "Paramount+", "Star+", "Pluto TV", "Vimeo", "Kick", "Mubi")

SOURCE_NAMES = {
    "stremio": "Stremio",
    "players": f"Players de vídeo ({_win.PLAYERS_HINT})",
    "browsers": "Sites de vídeo no navegador (YouTube, Netflix…)",
    "fullscreen": "Qualquer app em tela cheia (jogos…)",
}
# conteúdo com DRM sai preto na captura
DRM_SITES = ("Netflix", "Prime Video", "Disney+", "Max", "HBO", "Apple TV", "Paramount+", "Star+", "Globoplay")


def _site(title: str):
    return next((s for s in VIDEO_SITES if s in title), None)


_SEP = re.compile(r"\s+[-–—|·]\s+")
_COUNT = re.compile(r"^\(\d+\+?\)\s*")   # "(8) " de notificações no começo do título


def _video_page(title: str):
    """Site, se a aba for a página de um vídeo, e não a página inicial do site.

    "(8) Como fazer X - YouTube — Original profile" -> "YouTube"
    "YouTube — Original profile" -> None (o nome do site vem primeiro: página inicial)
    "Max Verstappen vence - Wikipedia" -> None (o site precisa ser um pedaço inteiro do título)
    """
    parts = [p.strip() for p in _SEP.split(_COUNT.sub("", title)) if p.strip()]
    for i, part in enumerate(parts):
        if part in VIDEO_SITES and i > 0:
            return part
    for s in VIDEO_SITES:  # "Prime Video: Nome do filme"
        if re.match(re.escape(s) + r"\s*:\s*\S", parts[0] if parts else ""):
            return s
    return None


def find_target(sources: dict | None = None):
    """Retorna (window_id, rótulo, em_janela) da janela de vídeo mais à frente, ou None.

    em_janela=True quando é um navegador fora da tela cheia: aí só o player interessa."""
    sources = sources or {"stremio": True, "browsers": True}
    for w in list_windows():  # da frente para trás
        if w.w < MIN_W or w.h < MIN_H:
            continue
        if w.app in STREMIO:
            if sources.get("stremio"):
                return w.id, "Stremio", False
            continue
        if w.app in PLAYERS:
            if sources.get("players"):
                return w.id, app_label(w.app), False
            continue
        if w.app in IGNORE:
            continue
        if w.app in BROWSERS and sources.get("browsers"):
            site = _site(w.title) if w.fullscreen else _video_page(w.title)
            if site:
                return w.id, site, not w.fullscreen
        if w.fullscreen and sources.get("fullscreen"):
            return w.id, (_site(w.title) if w.app in BROWSERS else None) or app_label(w.app), False
    return None


class VideoRegion:
    """Acha o player numa janela comum do navegador: é a parte que se mexe.

    Cada pixel fica "quente" quando muda e esfria em alguns segundos. O player é o maior
    bloco quente; anúncios ou miniaturas animadas pequenas ficam de fora. Se nada se mexe
    por HOLD segundos (vídeo pausado), devolve None e as lâmpadas voltam à luz normal."""

    DIFF = 0.08      # mudança mínima de um pixel entre quadros (0..1) para contar movimento
    HOT_TAU = 3.0    # s para um pixel esfriar
    HOLD = 20.0      # s sem movimento até desistir do vídeo
    MIN_SIDE = 0.12  # o player ocupa pelo menos isso da largura e da altura da janela

    def __init__(self):
        self.reset()

    def reset(self):
        self.prev = self.heat = self.box = None
        self.last_t = self.last_motion = 0.0

    def crop(self, rgb: np.ndarray, now: float):
        if self.prev is None or self.prev.shape != rgb.shape:  # janela nova ou redimensionada
            self.prev, self.box, self.last_t = rgb, None, now
            self.heat = np.zeros(rgb.shape[:2], np.float32)
            return None
        d = np.abs(rgb - self.prev)   # np.maximum: igual a max(axis=2), e bem mais rápido com 3 canais
        moving = np.maximum(np.maximum(d[..., 0], d[..., 1]), d[..., 2]) > self.DIFF
        self.prev = rgb
        self.heat *= math.exp(-max(0.0, now - self.last_t) / self.HOT_TAU)
        self.last_t = now
        self.heat[moving] = 1.0
        if moving.mean() > 0.003:
            box = self._find_box(self.heat > 0.3)
            if box:
                self.last_motion = now
                if self.box is None or self._differs(box, rgb.shape):
                    self.box = box
        if self.box is None or now - self.last_motion > self.HOLD:
            return None
        y0, y1, x0, x1 = self.box
        return rgb[y0:y1, x0:x1]

    def relative_box(self):
        """O player dentro da janela: (x0, y0, x1, y1), de 0 a 1."""
        h, w = self.prev.shape[:2]
        y0, y1, x0, x1 = self.box
        return x0 / w, y0 / h, x1 / w, y1 / h

    def _find_box(self, hot):
        h, w = hot.shape
        if hot.sum() < 0.01 * h * w:
            return None
        x0, x1 = _main_run(hot.mean(axis=0))
        y0, y1 = _main_run(hot[:, x0:x1].mean(axis=1))
        if x1 - x0 < self.MIN_SIDE * w or y1 - y0 < self.MIN_SIDE * h:
            return None
        return y0, y1, x0, x1

    def _differs(self, box, shape):
        """Só troca o recorte numa mudança de verdade, para ele não ficar tremendo."""
        h, w = shape[:2]
        lim = (0.06 * h, 0.06 * h, 0.06 * w, 0.06 * w)
        return any(abs(a - b) > m for a, b, m in zip(box, self.box, lim))


def _main_run(frac: np.ndarray, rel: float = 0.25, gap: int = 3):
    """Maior trecho contínuo (tolerando buracos pequenos) onde frac passa de rel·máximo."""
    on = frac > rel * float(frac.max())
    best, start, last = (0, len(frac)), None, None
    best_len = 0
    for i, v in enumerate(on):
        if not v:
            continue
        if start is None or i - last > gap:
            start = i
        last = i
        if last + 1 - start > best_len:
            best, best_len = (start, last + 1), last + 1 - start
    return best
