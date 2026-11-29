"""Transforma os quadros do vídeo em cor e brilho para cada lâmpada.

As ideias para dar imersão:

* Brilho adaptativo, como o olho: o app aprende o nível médio de luz do que está
  passando (constante de ~8 s) e reage ao contraste em relação a ele. Um filme escuro
  fica com uma luz baixa e confortável e uma explosão nele ainda estoura. Uma cena
  clara não prende a lâmpada em 100% o tempo todo.
* Ataque rápido, queda lenta: clarões acendem na hora e se apagam devagar, como o
  brilho que fica no olho.
* Corte de cena: quando a imagem muda de uma vez, a cor troca junto em vez de
  "escorregar" lentamente para a nova (o brilho só cai um pouco mais rápido).
* Cor real da cena: tarjas pretas são ignoradas, pixels coloridos pesam mais, e
  cenas sem cor viram luz branca quente ou fria conforme o tom da imagem, em vez
  do branco azulado e frio que a lâmpada faz com saturação baixa.
* Posição: cada lâmpada pode seguir uma parte da tela (lado esquerdo, direito…) ou a
  segunda cor mais presente na cena.
* Correção para LED: amarelos e laranjas de LED RGB puxam para o verde, então o matiz
  é ajustado para a lâmpada mostrar a cor que se vê na tela.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


@dataclass
class Profile:
    tau_color: float   # s para a cor chegar ~63% do caminho numa mudança gradual
    tau_up: float      # s para o brilho subir (clarões)
    tau_down: float    # s para o brilho cair
    tau_cut: float     # s numa troca de cena (0 = instantâneo)
    sat_boost: float
    fps: int           # quadros analisados por segundo
    send_hz: int       # comandos por segundo para cada lâmpada


PROFILES = {
    "rapida": Profile(tau_color=0.12, tau_up=0.02, tau_down=0.35, tau_cut=0.0, sat_boost=1.35, fps=15, send_hz=15),
    "cinema": Profile(tau_color=0.9, tau_up=0.25, tau_down=1.3, tau_cut=0.3, sat_boost=1.25, fps=10, send_hz=8),
}

ADAPT_TAU = 8.0       # s da "adaptação do olho"
CUT_THRESHOLD = 0.12  # diferença média entre quadros (0..1) que conta como corte

# matiz da tela -> matiz para LED RGB (pontos interpolados)
_HUE_IN = [0, 25, 45, 60, 90, 120, 180, 240, 270, 300, 330, 360]
_HUE_OUT = [0, 14, 30, 45, 85, 120, 182, 238, 266, 300, 334, 360]


def led_hue(h: float) -> float:
    return float(np.interp(h % 360, _HUE_IN, _HUE_OUT)) % 360


def screen_hue(h: float) -> float:
    """O inverso de led_hue: a cor da lâmpada como ela aparece na tela."""
    return float(np.interp(h % 360, _HUE_OUT, _HUE_IN)) % 360


def smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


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
    out = img[r[0]:r[-1] + 1, c[0]:c[-1] + 1]
    return out if out.shape[0] >= 4 and out.shape[1] >= 4 else img


def thumbnail(img: np.ndarray, gh: int = 9, gw: int = 16) -> np.ndarray:
    h, w, _ = img.shape
    ys = np.linspace(0, h, min(gh, h) + 1).astype(int)[:-1]
    xs = np.linspace(0, w, min(gw, w) + 1).astype(int)[:-1]
    t = np.add.reduceat(np.add.reduceat(img, ys, axis=0), xs, axis=1)
    cy = np.diff(np.append(ys, h))[:, None, None]
    cx = np.diff(np.append(xs, w))[None, :, None]
    return t / (cy * cx)


@dataclass
class Sample:
    hue: float = 30.0
    sat: float = 0.0
    coverage: float = 0.0   # quanto da parte colorida da imagem é dessa cor
    colorful: float = 0.0   # 0 = cena sem cor, 1 = bem colorida
    luma: float = 0.0       # luminância média
    bright: float = 0.0     # brilho percebido (média + partes claras)
    warmth: float = 0.0     # >0 imagem puxada para o quente, <0 para o frio
    hue2: float | None = None
    sat2: float = 0.0
    coverage2: float = 0.0


def _peak_color(h, s, w, peak_hue):
    dist = np.abs(((h - peak_hue + 180) % 360) - 180)
    sel = (dist < 30) & (w > 0)
    ws = w[sel]
    if ws.sum() <= 0:
        return peak_hue, 0.0, 0.0
    hr = np.radians(h[sel])
    hue = math.degrees(math.atan2(float((np.sin(hr) * ws).sum()), float((np.cos(hr) * ws).sum()))) % 360
    sat = float((s[sel] * ws).sum() / ws.sum())
    return hue, sat, float(ws.sum() / max(w.sum(), 1e-6))


def analyze(img: np.ndarray) -> Sample:
    """img: (H,W,3) float 0..1, já sem tarjas."""
    px = img.reshape(-1, 3)
    n = len(px)
    lum = px @ LUMA
    out = Sample()
    out.luma = float(lum.mean())
    # céu/sol numa parte da tela também deixa a cena "clara"
    out.bright = 0.6 * out.luma + 0.4 * float(np.percentile(lum, 85))
    mean = px.mean(axis=0)
    out.warmth = float(mean[0] - mean[2]) / max(float(mean.max()), 0.05)

    h, s, v = rgb_to_hsv_arrays(px)
    # pixels coloridos e não muito escuros pesam mais
    w = np.where((s > 0.12) & (v > 0.08), v * np.clip(s, 0, 1) ** 1.5, 0.0)
    total = float(w.sum())
    out.colorful = min(1.0, total / (0.05 * n))
    if total < 1e-4 * n:
        return out

    bins = 36
    hist, _ = np.histogram(h, bins=bins, range=(0, 360), weights=w)
    k = np.array([0.25, 0.5, 1.0, 0.5, 0.25])
    smooth = np.convolve(np.concatenate([hist[-2:], hist, hist[:2]]), k, mode="valid")
    p1 = int(np.argmax(smooth))
    out.hue, out.sat, out.coverage = _peak_color(h, s, w, (p1 + 0.5) * 10)

    # segunda cor: o maior pico a pelo menos 60° da primeira
    idx = np.arange(bins)
    far = np.abs(((idx - p1 + bins / 2) % bins) - bins / 2) >= 6
    rest = np.where(far, smooth, 0)
    p2 = int(np.argmax(rest))
    if rest[p2] >= 0.2 * smooth[p1]:
        out.hue2, out.sat2, out.coverage2 = _peak_color(h, s, w, (p2 + 0.5) * 10)
    return out


REGION_SLICES = {
    "left": (slice(None), slice(0, 0.4)),
    "right": (slice(None), slice(0.6, 1.0)),
    "top": (slice(0, 0.4), slice(None)),
    "bottom": (slice(0.6, 1.0), slice(None)),
}


def region(img: np.ndarray, name: str) -> np.ndarray:
    if name not in REGION_SLICES:
        return img
    h, w, _ = img.shape
    ys, xs = REGION_SLICES[name]

    def cut(sl, size):
        if sl.start is None:
            return slice(None)
        return slice(int(sl.start * size), max(int(sl.stop * size), int(sl.start * size) + 1))
    return img[cut(ys, h), cut(xs, w)]


@dataclass
class Scene:
    """O que vale para a tela toda em um quadro."""
    dt: float
    cut: bool
    adapted: float
    luma: float
    samples: dict


class SceneAnalyzer:
    def __init__(self):
        self.adapted = None
        self.prev_thumb = None

    def reset(self):
        self.adapted = None
        self.prev_thumb = None

    def frame(self, rgb: np.ndarray, dt: float, regions: set) -> Scene:
        thumb = thumbnail(rgb)
        cut = False
        if self.prev_thumb is not None and self.prev_thumb.shape == thumb.shape:
            cut = float(np.abs(thumb - self.prev_thumb).mean()) > CUT_THRESHOLD
        self.prev_thumb = thumb

        img = crop_letterbox(rgb)
        samples = {"full": analyze(img)}
        for name in regions - {"full", "second"}:
            samples[name] = analyze(region(img, name))
        full = samples["full"]
        if self.adapted is None:
            self.adapted = full.bright
        else:
            self.adapted += (full.bright - self.adapted) * (1 - math.exp(-dt / ADAPT_TAU))
        return Scene(dt, cut, self.adapted, full.luma, samples)


def target_brightness(mode: str, bright: float, adapted: float) -> float:
    if mode == "fixed":
        return 1.0
    if mode == "screen":  # segue o brilho da tela (comportamento antigo)
        return 0.02 + 0.98 * min(1.0, bright / 0.65) ** 1.35
    # adaptativo: nível base conforme o "clima" do vídeo + contraste em relação a ele
    base = 0.10 + 0.50 * min(1.0, adapted / 0.5)
    stops = math.log2((bright + 0.03) / (adapted + 0.03))
    return min(1.0, max(0.03, base * 2 ** (0.9 * stops)))


def target_color(sample: Sample, position: str, profile: Profile):
    hue, sat, cov = sample.hue, sample.sat, sample.coverage
    if position == "second" and sample.hue2 is not None:
        hue, sat, cov = sample.hue2, sample.sat2, max(sample.coverage2, 0.5)
    sat = min(1.0, sat * profile.sat_boost) * (0.55 + 0.45 * min(1.0, cov * 1.5))
    # em cenas escuras a saturação dos pixels é quase só ruído: cor mais contida
    sat *= 0.6 + 0.4 * smoothstep(0.05, 0.3, sample.bright)

    # cena pouco colorida -> branco quente ou frio, como o tom da imagem
    if sample.warmth >= -0.04:
        nh, ns = 30.0, 0.25 + 0.2 * min(1.0, max(0.0, sample.warmth) * 4)
    else:
        nh, ns = 215.0, 0.08 + 0.1 * min(1.0, -sample.warmth * 4)
    c = smoothstep(0.02, 0.3, sample.colorful)
    x = c * sat * math.cos(math.radians(hue)) + (1 - c) * ns * math.cos(math.radians(nh))
    y = c * sat * math.sin(math.radians(hue)) + (1 - c) * ns * math.sin(math.radians(nh))
    return led_hue(math.degrees(math.atan2(y, x))), min(1.0, math.hypot(x, y))


class LightChannel:
    """Suavização de uma lâmpada. A cor anda no plano (s·cos h, s·sin h), então passa
    pelo branco quando troca para a cor oposta em vez de girar pelo arco-íris."""

    def __init__(self, position: str = "full"):
        self.position = position
        self.x = self.y = self.v = 0.0
        self.init = False

    def reset(self):
        self.init = False

    def update(self, scene: Scene, profile: Profile, mode: str):
        src = "full" if self.position == "second" else self.position
        sample = scene.samples.get(src) or scene.samples["full"]
        hue, sat = target_color(sample, self.position, profile)
        v = target_brightness(mode, sample.bright, scene.adapted)
        x, y = sat * math.cos(math.radians(hue)), sat * math.sin(math.radians(hue))
        if not self.init:
            self.x, self.y, self.v, self.init = x, y, v, True
        else:
            def k(tau):
                return 1.0 if tau <= 0 else 1 - math.exp(-scene.dt / tau)
            kc = k(profile.tau_cut) if scene.cut else k(profile.tau_color)
            if v < self.v - 0.15:  # fim de um clarão: o rastro mantém a cor dele enquanto apaga
                kc = min(kc, k(max(profile.tau_color, 0.3)))
            if v > self.v:   # subir: na hora em cortes/clarões
                kv = max(k(profile.tau_up), k(profile.tau_cut) if scene.cut else 0.0)
            else:            # descer: sempre com "brilho residual", um pouco mais rápido num corte
                kv = k(min(profile.tau_down, 0.5) if scene.cut else profile.tau_down)
            self.x += (x - self.x) * kc
            self.y += (y - self.y) * kc
            self.v += (v - self.v) * kv
        return math.degrees(math.atan2(self.y, self.x)) % 360, min(1.0, math.hypot(self.x, self.y)), self.v
