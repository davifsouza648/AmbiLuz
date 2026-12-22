"""As cores dos presets, sem lâmpada."""
import pytest

from ambiluz.presets import PRESETS, sample

TIMES = [i / 20 for i in range(20 * 180)]   # três minutos, no ritmo em que o app calcula


@pytest.mark.parametrize("key", PRESETS)
def test_valores_validos_e_em_movimento(key):
    p = PRESETS[key]
    got = [sample(p, t, i) for i in (0, 1, 3) for t in TIMES]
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


def test_varias_lampadas_ficam_defasadas():
    for p in PRESETS.values():
        assert any(sample(p, t, 0)[0] != pytest.approx(sample(p, t, 1)[0], abs=2) for t in TIMES[:400])
