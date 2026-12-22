"""Presets: luzes em movimento (oceano, lareira, arco-íris…), sem depender de vídeo nem de música.

Cada preset passa em círculo por uma lista de cores e pode respirar, tremular como fogo ou ter
relâmpagos. sample() dá a cor de um instante, sem guardar estado: a interface usa a mesma conta
para desenhar os botões. Lâmpadas com o mesmo preset andam juntas: mesma cor, ao mesmo tempo, cada
uma com o seu brilho.

Quem manda as cores é o computador, então o movimento para quando o AmbiLuz fecha."""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

from .engine import led_hue
from .music import RETRY_EVERY, MusicLight

HZ = 20   # cores calculadas por segundo; o BulbSender só manda o que mudou


@dataclass(frozen=True)
class Preset:
    name: str
    stops: tuple            # cores por onde passa: (matiz na tela 0-360, saturação, brilho 0-1)
    step: float             # s de uma cor até a próxima
    hold: float = 0.0       # parte do passo parada na cor, antes de trocar
    even: bool = False      # velocidade constante, em vez de desacelerar em cada cor
    breath: tuple = (1.0, 0.0)    # (s de cada respiração, quanto o brilho cai)
    flicker: tuple = (1.0, 0.0)   # (tremores por segundo, quanto o brilho cai)
    storm: float = 0.0      # s entre relâmpagos, em média


PRESETS = {
    # quentes
    "por_do_sol": Preset("Pôr do sol", ((38, 0.95, 1.0), (22, 1.0, 0.95), (6, 0.9, 0.85), (340, 0.75, 0.8),
                                        (305, 0.7, 0.65), (340, 0.75, 0.8), (6, 0.9, 0.85), (22, 1.0, 0.95)), 9.0),
    "lareira": Preset("Lareira", ((16, 1.0, 1.0), (28, 0.95, 1.0), (10, 1.0, 0.85), (22, 1.0, 0.95)), 1.7,
                      flicker=(5.0, 0.55)),
    "vela": Preset("Vela", ((32, 0.85, 0.6), (28, 0.9, 0.55)), 4.0, flicker=(2.6, 0.3)),
    "lava": Preset("Lava", ((0, 1.0, 0.9), (14, 1.0, 1.0), (350, 1.0, 0.7), (24, 1.0, 0.95), (4, 1.0, 0.6)), 5.0,
                   breath=(11.0, 0.3)),
    # frios
    "oceano": Preset("Oceano", ((222, 1.0, 0.7), (205, 0.95, 0.9), (184, 0.9, 1.0), (200, 1.0, 0.85),
                                (232, 1.0, 0.6), (212, 0.95, 0.8)), 6.0, breath=(7.0, 0.35)),
    "aurora": Preset("Aurora", ((140, 0.95, 1.0), (165, 0.9, 0.9), (195, 0.85, 0.7), (270, 0.8, 0.85),
                                (305, 0.75, 0.8), (270, 0.8, 0.8), (175, 0.9, 0.9)), 7.0, breath=(9.0, 0.4)),
    "floresta": Preset("Floresta", ((125, 0.95, 0.75), (95, 0.95, 0.9), (145, 0.9, 0.7), (70, 0.9, 1.0),
                                    (110, 1.0, 0.8)), 7.0, breath=(10.0, 0.2)),
    "tempestade": Preset("Tempestade", ((228, 0.9, 0.35), (245, 0.8, 0.28), (215, 0.75, 0.4)), 8.0,
                         breath=(6.0, 0.3), storm=9.0),
    # todas as cores e misturas
    "arco_iris": Preset("Arco-íris", tuple((h, 1.0, 1.0) for h in range(0, 360, 60)), 6.0, even=True),
    "festa": Preset("Festa", tuple((h, 1.0, 1.0) for h in (330, 200, 50, 280, 120, 15, 230, 170)), 1.0, hold=0.75),
    "neon": Preset("Neon", ((315, 0.95, 1.0), (275, 0.95, 0.85), (190, 1.0, 1.0), (250, 0.95, 0.85)), 4.0, hold=0.3),
    "algodao_doce": Preset("Algodão-doce", ((340, 0.5, 1.0), (290, 0.4, 0.95), (210, 0.45, 1.0), (265, 0.4, 0.9)),
                           7.0, breath=(8.0, 0.15)),
}


def _smooth(x: float) -> float:
    return x * x * (3 - 2 * x)


def _random(n: int) -> float:
    """Número de 0 a 1 sempre igual para o mesmo n."""
    return math.sin(n * 127.1 + 11.7) * 43758.5453 % 1.0


def _noise(x: float) -> float:
    """Sobe e desce sem se repetir, de 0 a 1, com um valor novo a cada unidade de x."""
    n = math.floor(x)
    return _random(n) + (_random(n + 1) - _random(n)) * _smooth(x - n)


def _lightning(p: Preset, t: float) -> float:
    """Força do relâmpago neste instante, de 0 a 1: dois clarões, o segundo mais fraco."""
    slot = math.floor(t / p.storm)
    since = t - (slot + 0.1 + 0.7 * _random(slot)) * p.storm
    return max((force * math.exp(-(since - start) / 0.14) for start, force in ((0.0, 1.0), (0.45, 0.6))
                if since >= start), default=0.0)


def sample(p: Preset, t: float) -> tuple[float, float, float]:
    """A cor do preset no instante t (s): (matiz na tela, s, v)."""
    pos = t / p.step
    n = math.floor(pos)
    f = max(0.0, (pos - n - p.hold) / (1 - p.hold))
    if not p.even:
        f = _smooth(f)
    (h0, s0, v0), (h1, s1, v1) = p.stops[n % len(p.stops)], p.stops[(n + 1) % len(p.stops)]
    # pelo caminho mais curto da roda: misturar cores opostas passaria pelo branco
    h = h0 + ((h1 - h0 + 180) % 360 - 180) * f
    s, v = s0 + (s1 - s0) * f, v0 + (v1 - v0) * f
    period, depth = p.breath
    v *= 1 - depth * (0.5 + 0.5 * math.cos(2 * math.pi * t / period))
    speed, depth = p.flicker
    v *= 1 - depth * _noise(t * speed)
    if p.storm:
        flash = _lightning(p, t)
        s, v = s + (0.12 - s) * flash, v + (1 - v) * flash
    return h % 360, s, v


class PresetRunner:
    """As lâmpadas com um preset. Mesma forma do MusicRunner."""

    def __init__(self):
        self.lights: dict[str, MusicLight] = {}
        self.presets: dict[str, str] = {}   # id da lâmpada -> chave em PRESETS
        self.lock = threading.RLock()
        self.thread = None

    @property
    def active(self):
        return bool(self.lights)

    def add(self, light_id, info, base, key):
        """Liga o preset nesta lâmpada. Bloqueia enquanto conecta (chame numa thread)."""
        with self.lock:
            self.presets[light_id] = key
            if light_id in self.lights:
                self.lights[light_id].base = base
                return
            ml = self.lights[light_id] = MusicLight(light_id, info, base)
            if self.thread is None:
                self.thread = threading.Thread(target=self._loop, daemon=True)
                self.thread.start()
        ml.connect()

    def remove(self, light_id):
        """Para o preset e deixa a lâmpada na luz escolhida. Bloqueia (chame numa thread)."""
        with self.lock:
            ml = self.lights.pop(light_id, None)
            self.presets.pop(light_id, None)
            if not self.lights:
                self.thread = None
        if ml:
            ml.close()

    def stop(self):
        for lid in list(self.lights):
            self.remove(lid)

    def set_preset(self, light_id, key):
        with self.lock:
            if light_id in self.lights:
                self.presets[light_id] = key

    def set_base(self, light_id, base):
        ml = self.lights.get(light_id)
        if ml:
            ml.base = base

    def identify(self, light_id) -> bool:
        ml = self.lights.get(light_id)
        return ml is not None and ml.identify()

    def light(self, light_id):
        """(cor (h LED, s, v) enviada agora ou None, erro ou None) desta lâmpada."""
        ml = self.lights.get(light_id)
        if ml is None:
            return None, None
        return (ml.sender.sent if ml.sender else None), (None if ml.sender else (ml.error or "conectando"))

    def _loop(self):
        groups = {}   # preset -> ids das lâmpadas conectadas que estão nele
        while self.thread is threading.current_thread():
            t0 = time.monotonic()
            with self.lock:
                lights = [(self.lights[lid], self.presets[lid]) for lid in sorted(self.lights)]
            before, groups = groups, {}
            for ml, key in lights:
                if ml.sender:
                    groups.setdefault(key, set()).add(ml.id)
            colours = {key: sample(PRESETS[key], t0) for key in groups}   # uma conta só por preset
            for ml, key in lights:
                if ml.sender is None:
                    if not ml.connecting and t0 - ml.last_try > RETRY_EVERY:
                        threading.Thread(target=ml.connect, daemon=True).start()
                    continue
                if key not in colours:   # conectou neste instante: entra na próxima volta
                    continue
                h, s, v = colours[key]
                ml.set_mode(None)
                if len(groups[key]) > 1 and groups[key] != before.get(key):
                    ml.sender.reset()    # alguém entrou ou saiu do grupo: todas reenviam juntas
                ml.sender.submit(led_hue(h), s, max(0.01, v * ml.base["v"]))
            time.sleep(max(0.0, 1 / HZ - (time.monotonic() - t0)))
