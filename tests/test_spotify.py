import colorsys

import numpy as np
import pytest

from ambiluz import spotify
from ambiluz.platform.common import Track, Window


def pixels(*cores):
    """[(matiz, saturação, valor, quantos)] -> (N, 3)"""
    return np.concatenate([np.tile(np.float32(colorsys.hsv_to_rgb(h / 360, s, v)), (n, 1)) for h, s, v, n in cores])


def test_paleta_em_ordem_de_presenca():
    p = spotify.palette(pixels((220, 0.9, 0.9, 700), (0, 0.9, 0.9, 300)))
    assert len(p) == 2
    assert abs(p[0][0] - 220) < 6 and min(p[1][0], 360 - p[1][0]) < 6


def test_paleta_limita_e_reforca_a_saturacao():
    p = spotify.palette(pixels(*[(h, 0.35, 0.8, 200) for h in range(0, 360, 50)]))
    assert len(p) == spotify.MAX_COLOURS and all(s >= spotify.MIN_SAT for _, s in p)


def test_capa_acinzentada_usa_o_tom_que_tem_e_cinza_fica_vazia():
    assert abs(spotify.palette(pixels((330, 0.1, 0.7, 500)))[0][0] - 330) < 6
    assert spotify.palette(pixels((0, 0.0, 0.5, 500))) == []


def test_ordem_das_cores_nao_pula():
    old = [(10, 1.0), (200, 1.0)]
    assert spotify.keep_order(old, [(205, 0.9), (12, 0.8), (90, 0.7)]) == [(12, 0.8), (205, 0.9), (90, 0.7)]


@pytest.fixture
def app(monkeypatch):
    """Spotify simulado: app.now é o que now_playing() devolve."""
    class App:
        now, downloads = ("closed", None), 0
    a = App()

    def download(url):
        a.downloads += 1
        return b""
    monkeypatch.setattr(spotify._app, "now_playing", lambda: a.now)
    monkeypatch.setattr(spotify._app, "download", download)
    monkeypatch.setattr(spotify._app, "decode_image", lambda data, size: pixels((120, 1, 1, 48 * 48)))
    return a


def test_troca_de_faixa_e_estados(app):
    w = spotify.SpotifyWatcher()
    app.now = "playing", Track("1", "A", "X", "https://capa/1")
    w._poll()
    assert w.playing and w.track.name == "A" and abs(w.track.palette[0][0] - 120) < 6
    app.now = "playing", Track("2", "B", "X", "https://capa/1")   # mesmo álbum: não baixa de novo
    w._poll()
    assert w.track.name == "B" and app.downloads == 1
    app.now = None, None     # sem resposta: vale o anterior
    w._poll()
    assert w.playing
    app.now = "closed", None
    w._poll()
    assert w.state == "closed" and not w.playing


def test_janela_do_spotify_e_a_maior(monkeypatch):
    monkeypatch.setattr(spotify, "SPOTIFY", {"spotify"})
    monkeypatch.setattr(spotify, "can_grab", lambda: True)
    monkeypatch.setattr(spotify, "list_windows", lambda: [
        Window(1, "spotify", "", 0, 0, 500, 400), Window(2, "spotify", "", 0, 0, 900, 700),
        Window(3, "outro", "", 0, 0, 1920, 1080), Window(4, "spotify", "", 0, 0, 2000, 100)])
    assert spotify._spotify_window() == 2
    monkeypatch.setattr(spotify, "can_grab", lambda: False)   # sem permissão da tela: só a capa
    assert spotify._spotify_window() is None
