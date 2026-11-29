"""Encontra a janela do vídeo e captura só ela (mesmo com outras janelas por cima).

No navegador, a janela conta em tela cheia ou em qualquer tamanho, desde que a aba seja
a página de um vídeo. Fora da tela cheia, VideoRegion acha o player pela parte da janela
que se mexe e recorta só ela, para a página em volta (miniaturas, comentários) não
contaminar a cor."""
from __future__ import annotations

import math
import re

import numpy as np
import Quartz as Q

MIN_W, MIN_H = 400, 300

# apps de vídeo: qualquer janela visível conta
PLAYERS = {"VLC", "IINA", "QuickTime Player", "Infuse", "Infuse 7", "Infuse 8", "Plex", "Plex HTPC",
           "Kodi", "mpv", "Movist", "Movist Pro", "Elmedia Player", "TV", "Jellyfin Media Player"}
BROWSERS = {"Firefox", "Google Chrome", "Safari", "Arc", "Brave Browser", "Microsoft Edge", "Opera",
            "Vivaldi", "Chromium", "Orion", "Zen", "Zen Browser", "Firefox Developer Edition"}
# sites de vídeo: em tela cheia basta o nome no título; em janela, precisa ser a página de um vídeo
VIDEO_SITES = ("YouTube", "Netflix", "Prime Video", "Disney+", "Max", "HBO", "Globoplay", "Twitch",
               "Crunchyroll", "Apple TV", "Paramount+", "Star+", "Pluto TV", "Vimeo", "Kick", "Mubi")
# nunca são "vídeo em tela cheia"
IGNORE = {"Finder", "Dock", "Window Server", "loginwindow", "Control Center", "Notification Center",
          "Spotlight", "screencaptureui", "AmbiLuz", "Python", "Terminal", "iTerm2", "Code"}

SOURCE_NAMES = {
    "stremio": "Stremio",
    "players": "Players de vídeo (VLC, IINA, QuickTime…)",
    "browsers": "Sites de vídeo no navegador (YouTube, Netflix…)",
    "fullscreen": "Qualquer app em tela cheia (jogos…)",
}
# conteúdo com DRM sai preto na captura
DRM_SITES = ("Netflix", "Prime Video", "Disney+", "Max", "HBO", "Apple TV", "Paramount+", "Star+", "Globoplay")


def _displays():
    err, ids, n = Q.CGGetActiveDisplayList(16, None, None)
    return [Q.CGDisplayBounds(i) for i in ids[:n]] if err == 0 else [Q.CGDisplayBounds(Q.CGMainDisplayID())]


def _is_fullscreen(b, displays) -> bool:
    return any(abs(b["X"] - d.origin.x) < 2 and abs(b["Y"] - d.origin.y) < 2
               and b["Width"] >= d.size.width - 2 and b["Height"] >= d.size.height - 2 for d in displays)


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
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    windows = Q.CGWindowListCopyWindowInfo(opts, Q.kCGNullWindowID) or []
    displays = None
    for w in windows:  # já vem da frente para trás
        if w.get("kCGWindowLayer", 0) != 0:
            continue
        b = w.get("kCGWindowBounds", {})
        if b.get("Width", 0) < MIN_W or b.get("Height", 0) < MIN_H:
            continue
        owner = w.get("kCGWindowOwnerName") or ""
        title = w.get("kCGWindowName") or ""
        wid = w["kCGWindowNumber"]
        if owner == "Stremio":
            if sources.get("stremio"):
                return wid, "Stremio", False
            continue
        if owner in PLAYERS:
            if sources.get("players"):
                return wid, owner, False
            continue
        if owner in IGNORE:
            continue
        want_browser = owner in BROWSERS and sources.get("browsers")
        if not (want_browser or sources.get("fullscreen")):
            continue
        displays = displays or _displays()
        full = _is_fullscreen(b, displays)
        if want_browser:
            site = _site(title) if full else _video_page(title)
            if site:
                return wid, site, not full
        if full and sources.get("fullscreen"):
            return wid, (_site(title) if owner in BROWSERS else None) or owner, False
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
        moving = np.abs(rgb - self.prev).max(axis=2) > self.DIFF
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


def grab_window(window_id: int, target_w: int = 160) -> np.ndarray | None:
    """Captura a janela -> RGB float (h,w,3) pequeno."""
    img = Q.CGWindowListCreateImage(Q.CGRectNull, Q.kCGWindowListOptionIncludingWindow, window_id,
                                    Q.kCGWindowImageBoundsIgnoreFraming | Q.kCGWindowImageNominalResolution)
    if img is None:
        return None
    w, h, bpr = Q.CGImageGetWidth(img), Q.CGImageGetHeight(img), Q.CGImageGetBytesPerRow(img)
    if w == 0 or h == 0:
        return None
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(img))
    frame = np.frombuffer(data, np.uint8).reshape(h, bpr // 4, 4)[:, :w]
    step = max(1, w // target_w)
    return frame[::step, ::step, 2::-1].astype(np.float32) / 255.0  # BGRA -> RGB
