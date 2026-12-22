"""As cores dos presets, sem lâmpada."""
import threading
import time

import pytest

from ambiluz import music
from ambiluz.presets import PRESETS, PresetRunner, sample

TIMES = [i / 20 for i in range(20 * 180)]   # três minutos, no ritmo em que o app calcula


@pytest.mark.parametrize("key", PRESETS)
def test_valores_validos_e_em_movimento(key):
    p = PRESETS[key]
    got = [sample(p, t) for t in TIMES]
    assert all(0 <= h < 360 and 0 <= s <= 1 and 0 < v <= 1 for h, s, v in got)
    assert max(v for _, _, v in got) > 0.55
    assert len({(round(h), round(v, 1)) for h, _, v in got}) > 8


def hue_gap(a, b):
    return abs((a - b + 180) % 360 - 180)


@pytest.mark.parametrize("key", [k for k, p in PRESETS.items() if not p.storm and not p.hold and p.flicker[1] == 0])
def test_os_calmos_nao_dao_saltos(key):
    got = [sample(PRESETS[key], t) for t in TIMES]
    for (h0, _, v0), (h1, _, v1) in zip(got, got[1:]):
        assert hue_gap(h0, h1) < 3 and abs(v0 - v1) < 0.03


def test_temas():
    hues = {k: [sample(p, t)[0] for t in TIMES] for k, p in PRESETS.items()}
    for key in ("lareira", "vela", "lava"):
        assert all(h < 42 or h > 345 for h in hues[key]), key
    assert all(180 <= h <= 235 for h in hues["oceano"])
    assert {int(h // 30) for h in hues["arco_iris"]} == set(range(12))   # passa por todas as cores


def test_relampagos_sao_raros():
    """Clarões demais incomodam e podem ser perigosos para quem tem epilepsia: menos de 3 por segundo."""
    v = [sample(PRESETS["tempestade"], t)[2] for t in TIMES]
    flashes = [t for t, a, b in zip(TIMES[1:], v, v[1:]) if b - a > 0.15]
    assert 10 < len(flashes) < 60
    assert all(b - a > 0.34 for a, b in zip(flashes, flashes[1:]))


class FakeBulb:
    ip = version = last_error = None

    def __init__(self):
        self.lock, self.sent = threading.RLock(), []

    def set_hsv(self, *hsv):
        self.sent.append((time.monotonic(), *hsv))

    def __getattr__(self, name):
        return lambda *a, **k: None


def test_mesmo_preset_anda_sincronizado(monkeypatch):
    """A segunda lâmpada entra depois e passa a mandar as mesmas cores, nos mesmos instantes."""
    bulbs = {}
    monkeypatch.setattr(music, "make_light", lambda lid, info: bulbs.setdefault(lid, FakeBulb()))
    r = PresetRunner()
    base = {"mode": "white", "h": 0, "s": 1, "kelvin": 2700, "v": 1.0}
    try:
        r.add("a", {}, base, "oceano")
        time.sleep(0.4)
        r.add("b", {}, {**base, "v": 0.5}, "festa")
        time.sleep(0.2)
        r.set_preset("b", "oceano")      # agora as duas têm o mesmo
        start = time.monotonic() + 0.3
        time.sleep(2.3)
    finally:
        r.stop()
    a, b = ([x for x in bulbs[k].sent if x[0] > start] for k in "ab")
    assert len(a) > 3 and len(b) > 3
    for t in (start + 0.4 + i / 10 for i in range(14)):   # a cor em que cada uma está em cada instante
        (_, ha, sa, va), (_, hb, sb, vb) = ([x for x in seq if x[0] <= t][-1] for seq in (a, b))
        assert hue_gap(ha, hb) < 3 and abs(sa - sb) < 0.05 and abs(va * 0.5 - vb) < 0.03   # cada uma com seu brilho
