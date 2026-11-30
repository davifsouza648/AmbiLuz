"""Spotify: o que está tocando e as cores da música.

O que está tocando é lido do app do Spotify no Mac por AppleScript, sem conta de
desenvolvedor nem login. Na primeira vez o macOS pergunta se o AmbiLuz pode controlar o
Spotify (Automação). Nunca abre o Spotify: só pergunta quando ele já está aberto.

As cores vêm de dois lugares:
* Canvas (a capa animada): o Spotify não oferece o vídeo por API, então ele é lido da
  própria janela do Spotify, quando o painel "Tocando agora" está na tela. O Canvas é a
  parte da janela que se mexe (o mesmo jeito que o app acha o player no navegador), e as
  cores acompanham a animação.
* Capa do álbum: baixada pela URL que o Spotify informa. Vale quando o Canvas não está
  visível ou a música não tem um.

Nos dois, as cores são as mais presentes entre os pixels coloridos. Imagens quase sem cor
usam o leve tom que tiverem, reforçado: luz branca forte pulsando não fica bonita."""
from __future__ import annotations

import math
import subprocess
import threading
import time
from dataclasses import dataclass, field

from collections import deque

import numpy as np

from .capture import VideoRegion, grab_window
from .engine import rgb_to_hsv_arrays, thumbnail

BUNDLE = "com.spotify.client"
POLL = 1.0           # s entre perguntas ao Spotify
MAX_COLOURS = 4
MIN_SAT = 0.6        # saturação mínima das cores da paleta
CANVAS_EVERY = 0.2   # s entre capturas da janela do Spotify
CANVAS_SPAN = 2.0    # s de animação que formam a paleta do Canvas
CANVAS_FRESH = 3.0   # s até a paleta do Canvas valer como atual

SCRIPT = f'''if application id "{BUNDLE}" is running then
    tell application id "{BUNDLE}"
        with timeout of 3 seconds
            set s to player state as text
            if s is "stopped" then return s
            set t to current track
            return s & tab & (id of t) & tab & (name of t) & tab & (artist of t) & tab & (artwork url of t)
        end timeout
    end tell
end if
return "closed"'''


@dataclass
class Track:
    id: str
    name: str
    artist: str
    artwork: str
    palette: list = field(default_factory=list)   # [(matiz na tela, saturação)], a mais presente primeiro


class SpotifyWatcher(threading.Thread):
    """Pergunta ao Spotify a cada segundo. state: playing | paused | stopped | closed | denied."""

    def __init__(self):
        super().__init__(daemon=True)
        self.state = "closed"
        self.track: Track | None = None
        self.running = True
        self.palettes = {}   # artwork url -> paleta (a mesma capa não é baixada de novo)

    @property
    def playing(self):
        return self.state == "playing"

    def stop(self):
        self.running = False

    def run(self):
        while self.running:
            t0 = time.monotonic()
            try:
                self._poll()
            except Exception as e:
                print(f"[AmbiLuz] Spotify: {e!r}", flush=True)
            time.sleep(max(0.1, POLL - (time.monotonic() - t0)))

    def _poll(self):
        r = subprocess.run(["/usr/bin/osascript", "-e", SCRIPT], capture_output=True, text=True, timeout=8)
        if r.returncode != 0:
            if "-1743" in r.stderr:  # o usuário não deixou controlar o Spotify
                self.state = "denied"
            elif "-1712" not in r.stderr:  # -1712: Spotify ocupado, tenta no próximo
                print(f"[AmbiLuz] Spotify: {r.stderr.strip()}", flush=True)
            return
        parts = r.stdout.rstrip("\n").split("\t")
        if len(parts) < 5:
            self.state = parts[0] if parts[0] in ("stopped", "closed") else "stopped"
            return
        state, tid, name, artist, art = parts[:5]
        if self.track is None or self.track.id != tid:
            track = Track(tid, name, artist, art)
            track.palette = self._palette(art)
            self.track = track
        self.state = state if state in ("playing", "paused") else "stopped"

    def _palette(self, url):
        if not url.startswith("https://"):
            return []
        if url not in self.palettes:
            try:
                self.palettes[url] = cover_palette(download(url))
            except Exception as e:
                print(f"[AmbiLuz] capa do álbum: {e!r}", flush=True)
                return []
        return self.palettes[url]


def download(url):
    """Baixa pelo macOS (certificados do sistema; o Python do app não traz os dele)."""
    from Foundation import NSURL, NSData
    data, err = NSData.dataWithContentsOfURL_options_error_(NSURL.URLWithString_(url), 0, None)
    if data is None:
        raise ConnectionError(str(err.localizedDescription()) if err else "falha no download")
    return data


def _pixels(data, size=48) -> np.ndarray:
    """Imagem (JPEG/PNG, NSData) -> RGB float (size, size, 3)."""
    import Quartz as Q
    from AppKit import NSBitmapImageRep
    rep = NSBitmapImageRep.imageRepWithData_(data)
    if rep is None:
        raise ValueError("imagem inválida")
    ctx = Q.CGBitmapContextCreate(None, size, size, 8, size * 4, Q.CGColorSpaceCreateWithName(Q.kCGColorSpaceSRGB),
                                  Q.kCGImageAlphaPremultipliedLast)
    Q.CGContextDrawImage(ctx, Q.CGRectMake(0, 0, size, size), rep.CGImage())
    img = Q.CGBitmapContextCreateImage(ctx)
    raw = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(img))
    bpr = Q.CGImageGetBytesPerRow(img)
    px = np.frombuffer(raw, np.uint8).reshape(size, bpr // 4, 4)[:, :size, :3]
    return px.astype(np.float32) / 255.0


def cover_palette(data) -> list:
    return palette(_pixels(data).reshape(-1, 3))


def palette(px: np.ndarray) -> list:
    """Até MAX_COLOURS cores marcantes (matiz na tela, saturação) de pixels RGB (N, 3), a mais
    presente primeiro. Sem cores, usa o tom fraco que houver (capa acinzentada puxada para o
    rosa vira rosa). Imagem cinza de verdade: []."""
    h, s, v = rgb_to_hsv_arrays(px)
    for min_s, enough in ((0.2, 0.02), (0.06, 0.002)):  # (saturação mínima, peso mínimo por pixel)
        w = np.where((s > min_s) & (v > 0.15), v * s ** 1.5, 0.0)
        if w.sum() >= enough * len(px):
            break
    else:
        return []
    bins = 36
    hist, _ = np.histogram(h, bins=bins, range=(0, 360), weights=w)
    smooth = np.convolve(np.concatenate([hist[-2:], hist, hist[:2]]), [0.25, 0.5, 1.0, 0.5, 0.25], mode="valid")
    out, top = [], smooth.max()
    while len(out) < MAX_COLOURS:
        p = int(np.argmax(smooth))
        if smooth[p] < 0.1 * top:
            break
        centre = (p + 0.5) * 10
        near = (np.abs(((h - centre + 180) % 360) - 180) < 20) & (w > 0)
        hr = np.radians(h[near])
        ww = w[near]
        hue = math.degrees(math.atan2(float((np.sin(hr) * ww).sum()), float((np.cos(hr) * ww).sum()))) % 360
        sat = float((s[near] * ww).sum() / ww.sum())
        # luz de lâmpada fica bonita bem colorida: cores desbotadas ganham saturação
        out.append((round(hue, 1), round(min(1.0, max(MIN_SAT, sat * 1.3)), 3)))
        idx = np.arange(bins)
        smooth = np.where(np.abs(((idx - p + bins / 2) % bins) - bins / 2) < 4, 0, smooth)  # ±35°
    return out


def _spotify_window():
    """A janela principal do Spotify na tela (id), ou None."""
    import Quartz as Q
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    best, area = None, 0
    for w in Q.CGWindowListCopyWindowInfo(opts, Q.kCGNullWindowID) or []:
        if w.get("kCGWindowOwnerName") != "Spotify" or w.get("kCGWindowLayer", 0) != 0:
            continue
        b = w.get("kCGWindowBounds", {})
        a = b.get("Width", 0) * b.get("Height", 0)
        if b.get("Width", 0) >= 400 and b.get("Height", 0) >= 300 and a > area:
            best, area = w["kCGWindowNumber"], a
    return best


class CanvasReader(threading.Thread):
    """Lê as cores do Canvas na janela do Spotify enquanto a música toca.

    palette: cores dos últimos CANVAS_SPAN s de animação; at: quando foi atualizada."""

    def __init__(self, watcher: SpotifyWatcher):
        super().__init__(daemon=True)
        self.watcher = watcher
        self.running = True
        self.palette = []
        self.at = 0.0
        self.region = VideoRegion()
        self.wid = None
        self.frames = deque()   # (tempo, pixels (N, 3)) de cada captura do Canvas
        self.last_palette = 0.0

    def stop(self):
        self.running = False

    @property
    def fresh(self):
        return bool(self.palette) and time.monotonic() - self.at < CANVAS_FRESH

    def run(self):
        last_find = 0.0
        while self.running:
            t0 = time.monotonic()
            try:
                if not self.watcher.playing:
                    self.region.reset()
                    self.frames.clear()
                    time.sleep(0.5)
                    continue
                if t0 - last_find > 2.0:
                    wid, last_find = _spotify_window(), t0
                    if wid != self.wid:
                        self.wid = wid
                        self.region.reset()
                        self.frames.clear()
                self._step(t0)
            except Exception as e:
                print(f"[AmbiLuz] Canvas: {e!r}", flush=True)
                time.sleep(1)
            time.sleep(max(0.02, CANVAS_EVERY - (time.monotonic() - t0)))

    def _step(self, now):
        rgb = grab_window(self.wid, 240) if self.wid else None
        crop = self.region.crop(rgb, now) if rgb is not None else None
        if crop is not None and crop.shape[0] >= 8 and crop.shape[1] >= 8:
            self.frames.append((now, thumbnail(crop, 12, 12).reshape(-1, 3)))
        while self.frames and now - self.frames[0][0] > CANVAS_SPAN:
            self.frames.popleft()
        if self.frames and now - self.last_palette >= 0.5:
            self.last_palette = now
            p = palette(np.concatenate([f for _, f in self.frames]))
            if p:
                self.palette, self.at = keep_order(self.palette, p), now


def keep_order(old: list, new: list) -> list:
    """A paleta nova na ordem da antiga (cada cor no lugar da mais parecida), para a lâmpada
    não pular de cor quando duas cores trocam de posição na animação."""
    rest, out = list(new), []
    for h0, _ in old:
        if not rest:
            break
        best = min(rest, key=lambda c: abs((c[0] - h0 + 180) % 360 - 180))
        if abs((best[0] - h0 + 180) % 360 - 180) < 40:
            out.append(best)
            rest.remove(best)
    return out + rest
