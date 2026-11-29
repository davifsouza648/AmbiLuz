"""Analisa frames da tela e calcula a cor ambiente (H, S, V) para a lâmpada."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
BRIGHT_FULL = 0.65   # brilho de cena a partir do qual a lâmpada vai a 100%


@dataclass
class Profile:
    name: str
    alpha: float          # suavização por frame (0..1) em mudanças pequenas
    cut_alpha: float      # suavização em cortes de cena (mudança grande)
    sat_boost: float      # multiplica a saturação
    min_v: float          # brilho mínimo (0..1) em cenas escuras
    gamma: float          # curva de brilho (maior = mais diferença entre cena escura e clara)
    cut_threshold: float = 0.45  # tamanho da mudança considerada "corte"/flash


PROFILES = {
    "cinema": Profile("Cinema (suave)", alpha=0.10, cut_alpha=0.45, sat_boost=1.25, min_v=0.02, gamma=1.35),
    "vibrante": Profile("Vibrante", alpha=0.22, cut_alpha=0.65, sat_boost=1.6, min_v=0.02, gamma=1.2),
    "acao": Profile("Ação / Games (rápido)", alpha=0.5, cut_alpha=0.9, sat_boost=1.4, min_v=0.02, gamma=1.3),
    # pisca junto com explosões/flashes: troca instantânea em mudanças bruscas
    "rapida": Profile("Rápida", alpha=0.45, cut_alpha=1.0, sat_boost=1.4, min_v=0.02, gamma=1.35, cut_threshold=0.25),
}


def rgb_to_hsv_arrays(px: np.ndarray):
    """px: (N,3) float 0..1 -> hue graus (N,), sat (N,), val (N,)"""
    r, g, b = px[:, 0], px[:, 1], px[:, 2]
    mx = px.max(axis=1)
    mn = px.min(axis=1)
    d = mx - mn
    safe = np.where(d > 1e-6, d, 1.0)
    h = np.where(mx == r, ((g - b) / safe) % 6.0,
        np.where(mx == g, (b - r) / safe + 2.0, (r - g) / safe + 4.0)) * 60.0
    h = np.where(d > 1e-6, h, 0.0)
    s = np.where(mx > 1e-6, d / np.where(mx > 1e-6, mx, 1.0), 0.0)
    return h, s, mx


def crop_letterbox(img: np.ndarray, thresh: float = 0.035) -> np.ndarray:
    """Remove as tarjas pretas (letterbox/pillarbox) para não 'apagar' a cor."""
    rows = img.mean(axis=(1, 2))
    cols = img.mean(axis=(0, 2))
    r = np.where(rows > thresh)[0]
    c = np.where(cols > thresh)[0]
    if r.size == 0 or c.size == 0:
        return img
    return img[r[0]:r[-1] + 1, c[0]:c[-1] + 1]


def analyze(rgb: np.ndarray):
    """rgb: imagem (H,W,3) float 0..1 já reduzida.
    Retorna (hue_graus, saturacao 0..1, luminancia_media 0..1, brilho_percebido 0..1)."""
    img = crop_letterbox(rgb)
    px = img.reshape(-1, 3)
    lum = px @ LUMA
    scene_luma = float(lum.mean())
    # céu/sol numa parte da tela também deixa a cena "clara"
    bright = 0.6 * scene_luma + 0.4 * float(np.percentile(lum, 85))

    h, s, v = rgb_to_hsv_arrays(px)
    # pixels coloridos e não muito escuros pesam mais
    w = v * np.clip(s, 0, 1) ** 1.5
    w = np.where((s > 0.12) & (v > 0.08), w, 0.0)
    total = float(w.sum())

    if total < 1e-3 * len(px):
        # cena praticamente sem cor (preto e branco, cinza): luz neutra levemente quente
        return 35.0, 0.12, scene_luma, bright

    # histograma de matiz ponderado, suavizado de forma circular
    bins = 36
    hist, _ = np.histogram(h, bins=bins, range=(0, 360), weights=w)
    k = np.array([0.25, 0.5, 1.0, 0.5, 0.25])
    padded = np.concatenate([hist[-2:], hist, hist[:2]])
    smooth = np.convolve(padded, k, mode="valid")
    peak = int(np.argmax(smooth))
    peak_hue = (peak + 0.5) * (360 / bins)

    # média vetorial dos pixels perto do pico -> cor dominante "real"
    dist = np.abs(((h - peak_hue + 180) % 360) - 180)
    sel = (dist < 30) & (w > 0)
    ws = w[sel]
    hr = np.radians(h[sel])
    hue = math.degrees(math.atan2(float((np.sin(hr) * ws).sum()), float((np.cos(hr) * ws).sum()))) % 360
    sat = float((s[sel] * ws).sum() / max(ws.sum(), 1e-6))
    # fração da imagem dominada por essa cor: se for pouca, diminui a saturação
    coverage = float(ws.sum() / max(w.sum(), 1e-6)) * min(1.0, total / (0.08 * len(px)))
    sat *= 0.55 + 0.45 * min(1.0, coverage)
    return hue, sat, scene_luma, bright


class Smoother:
    """Suaviza no espaço (x=s·cos h, y=s·sin h, v): evita saltos de matiz e
    passa naturalmente pelo branco quando a cor troca para o lado oposto."""

    def __init__(self):
        self.x = 0.0
        self.y = 0.0
        self.v = 0.0
        self.init = False

    def update(self, h, s, v, profile: Profile):
        x = s * math.cos(math.radians(h))
        y = s * math.sin(math.radians(h))
        if not self.init:
            self.x, self.y, self.v, self.init = x, y, v, True
        else:
            delta = math.hypot(x - self.x, y - self.y) + abs(v - self.v)
            a = profile.cut_alpha if delta > profile.cut_threshold else profile.alpha
            self.x += (x - self.x) * a
            self.y += (y - self.y) * a
            self.v += (v - self.v) * a
        hue = math.degrees(math.atan2(self.y, self.x)) % 360
        sat = min(1.0, math.hypot(self.x, self.y))
        return hue, sat, self.v


class ColorEngine:
    def __init__(self, profile_key="cinema", max_brightness=1.0):
        self.profile = PROFILES[profile_key]
        self.max_brightness = max_brightness
        self.smoother = Smoother()
        self.last_luma = 1.0

    def set_profile(self, key):
        self.profile = PROFILES[key]

    def process(self, rgb: np.ndarray):
        p = self.profile
        hue, sat, luma, bright = analyze(rgb)
        self.last_luma = luma
        sat = min(1.0, sat * p.sat_boost)
        # escala contínua: noite ~5-10%, interior ~30%, sol/dia claro ~90-100%
        level = min(1.0, bright / BRIGHT_FULL) ** p.gamma
        v = p.min_v + (1.0 - p.min_v) * level
        h, s, v = self.smoother.update(hue, sat, v, p)
        return h, s, max(0.01, v * self.max_brightness)


def downsample_bgra(frame: np.ndarray, target_w: int = 160) -> np.ndarray:
    """frame BGRA uint8 (H,W,4) -> RGB float (h,w,3) pequeno."""
    step = max(1, frame.shape[1] // target_w)
    small = frame[::step, ::step, :3][..., ::-1]
    return small.astype(np.float32) / 255.0
