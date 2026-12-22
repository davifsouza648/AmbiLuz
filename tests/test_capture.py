import numpy as np
import pytest

from ambiluz import capture
from ambiluz.platform.common import Window

ALL = {"stremio": True, "players": True, "browsers": True, "fullscreen": True}


@pytest.mark.parametrize("title, site", [
    # macOS
    ("(8) Como fazer X - YouTube — Original profile", "YouTube"),
    ("YouTube — Original profile", None),
    ("Max Verstappen vence - Wikipedia", None),
    ("Prime Video: Nome do filme", "Prime Video"),
    ("Netflix", None),
    ("", None),
    # Linux
    ("Como fazer X - YouTube — Mozilla Firefox", "YouTube"),
    ("YouTube — Mozilla Firefox", None),
    ("(12) Trailer | Oficial - YouTube - Brave", "YouTube"),
    ("(99+) YouTube - Brave", None),
    ("Canal - Twitch - Google Chrome", "Twitch"),
    ("Prime Video: Nome do filme - Chromium", "Prime Video"),
    ("Meu projeto Max - VS Code", None),
])
def test_pagina_de_video(title, site):
    assert capture._video_page(title) == site


@pytest.fixture
def janelas(monkeypatch):
    monkeypatch.setattr(capture, "PLAYERS", {"vlc"})
    monkeypatch.setattr(capture, "BROWSERS", {"brave"})
    monkeypatch.setattr(capture, "STREMIO", {"stremio"})
    monkeypatch.setattr(capture, "IGNORE", {"plasmashell"})
    monkeypatch.setattr(capture, "app_label", {"vlc": "VLC"}.get)

    def set_windows(*windows):
        monkeypatch.setattr(capture, "list_windows", lambda: list(windows))
    return set_windows


def win(app, title="", id=1, w=1280, h=720, full=False):
    return Window(id, app, title, 0, 0, w, h, full)


def test_alvo_e_a_janela_mais_a_frente(janelas):
    janelas(win("editor", id=1), win("brave", "Filme - YouTube - Brave", id=2), win("vlc", id=3))
    assert capture.find_target(ALL) == (2, "YouTube", True)


def test_navegador_em_tela_cheia_aceita_so_o_nome_do_site(janelas):
    janelas(win("brave", "Netflix - Brave", full=True))
    assert capture.find_target(ALL) == (1, "Netflix", False)
    janelas(win("brave", "Netflix - Brave"))
    assert capture.find_target(ALL) is None


def test_player_usa_o_nome_amigavel(janelas):
    janelas(win("vlc", "filme.mkv"))
    assert capture.find_target(ALL) == (1, "VLC", False)


def test_fontes_desligadas(janelas):
    janelas(win("vlc"), win("stremio", id=2), win("brave", "X - YouTube - Brave", id=3))
    assert capture.find_target({**ALL, "players": False})[1] == "Stremio"
    assert capture.find_target({"browsers": True})[1] == "YouTube"
    assert capture.find_target({"players": False}) is None


def test_janela_pequena_e_apps_ignorados(janelas):
    janelas(win("vlc", w=300), win("plasmashell", full=True, id=2))
    assert capture.find_target(ALL) is None


def test_qualquer_app_em_tela_cheia(janelas, monkeypatch):
    monkeypatch.setattr(capture, "app_label", lambda app: app)
    janelas(win("jogo", full=True))
    assert capture.find_target(ALL) == (1, "jogo", False)
    assert capture.find_target({**ALL, "fullscreen": False}) is None


# ---------- player dentro da janela ----------
H, W = 90, 160
PLAYER = (slice(20, 70), slice(30, 120))


def pagina(rng, movendo=True, onde=PLAYER):
    frame = np.full((H, W, 3), 0.9, np.float32)
    frame[PLAYER] = 0.3
    if movendo:
        frame[onde] = rng.random(frame[onde].shape)
    return frame


def rodar(region, rng, start, seconds, **kw):
    out, t = None, start
    while t < start + seconds:
        out = region.crop(pagina(rng, **kw), t)
        t += 0.1
    return out, t


def test_acha_o_player_pela_parte_que_se_mexe():
    out, _ = rodar(capture.VideoRegion(), np.random.default_rng(1), 0, 2)
    assert abs(out.shape[0] - 50) <= 4 and abs(out.shape[1] - 90) <= 4


def test_pausado_vira_none_depois_de_hold():
    rng, r = np.random.default_rng(1), capture.VideoRegion()
    _, t = rodar(r, rng, 0, 2)
    out, t = rodar(r, rng, t, r.HOLD - 2, movendo=False)
    assert out is not None
    out, _ = rodar(r, rng, t, 4, movendo=False)
    assert out is None


def test_miniatura_animada_nao_conta():
    out, _ = rodar(capture.VideoRegion(), np.random.default_rng(1), 0, 2, onde=(slice(0, 9), slice(0, 16)))
    assert out is None


def test_janela_redimensionada_recomeca():
    rng, r = np.random.default_rng(1), capture.VideoRegion()
    rodar(r, rng, 0, 2)
    assert r.crop(np.zeros((50, 100, 3), np.float32), 3.0) is None and r.box is None
