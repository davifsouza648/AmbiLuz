import pytest

from ambiluz import wheel


@pytest.mark.parametrize("h, s", [(0, 1.0), (90, 0.5), (200, 0.8), (359, 0.1)])
def test_escolher_e_marcar_sao_inversos(h, s):
    assert wheel.pick(*wheel.place(h, s, 76), 76) == pytest.approx((h, s))


def test_fora_da_roda():
    assert wheel.pick(100, 0, 76) is None
    assert wheel.pick(100, 0, 76, clamp=True) == (0, 1.0)


def test_cores_no_lugar_e_cantos_transparentes():
    px = wheel.pixels(101)
    assert px[50, 98, :3].tolist()[0] == 255 and px[50, 98, 1] < 15      # vermelho à direita
    assert px[50, 50, :3].min() > 245                                    # branco no centro
    assert px[0, 0, 3] == 0 and px[2, 50, 1] > px[2, 50, 0] > px[2, 50, 2]  # verde-limão em cima
