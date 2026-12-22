"""Lista de janelas e captura do Linux, com o KWin e o portal simulados."""
import json
import sys
import threading
import time

import numpy as np
import pytest

if sys.platform == "darwin":
    pytest.skip("só no Linux", allow_module_level=True)
pytest.importorskip("gi")

from ambiluz import config  # noqa: E402
from ambiluz.platform.linux import capture, windows  # noqa: E402


def janela(id, app="firefox", client=(0, 0, 1000, 500), normal=True, full=False, frame=None):
    return {"id": id, "app": app, "title": "", "normal": normal, "fullscreen": full, "pid": 1,
            "client": list(client), "frame": list(frame or client)}


@pytest.fixture
def tela(monkeypatch):
    def set_windows(*w):
        monkeypatch.setattr(windows, "_all", lambda: list(w))
    return set_windows


# ---------- lista ----------
def test_so_o_kwin_pode_mandar_a_lista():
    lst = windows.WindowList()
    lst.kwin = ":1.15"
    lst._changed(":1.99", json.dumps([janela("falsa")]))
    assert lst.windows == [] and not lst.ready.is_set()
    lst._changed(":1.15", json.dumps([janela("a")]))
    assert [w["id"] for w in lst.windows] == ["a"] and lst.ready.is_set()


def test_paineis_ficam_fora_da_lista(tela):
    tela(janela("painel", "plasmashell", normal=False), janela("a", "Brave-Browser"))
    w, = windows.list_windows()
    assert (w.id, w.app, w.w, w.h) == ("a", "brave-browser", 1000, 500)


# ---------- janelas por cima ----------
def test_quanto_esta_tapado(tela):
    tela(janela("cima", client=(500, 0, 500, 500)), janela("video"), janela("baixo"))
    assert windows.covered("cima") == 0
    assert windows.covered("video") == pytest.approx(0.5, abs=0.02)
    assert windows.covered("baixo") == 1
    assert windows.covered("video", (0.6, 0.0, 1.0, 1.0)) == 1   # o player está todo atrás
    assert windows.covered("video", (0.0, 0.0, 0.4, 1.0)) == 0
    assert windows.covered("sumiu") == 1


def test_barra_de_titulo_da_janela_de_cima_conta(tela):
    tela(janela("cima", client=(0, 100, 1000, 400), frame=(0, 0, 1000, 500)), janela("video"))
    assert windows.covered("video") == 1


def test_o_que_esta_por_cima_fica_preto(tela, monkeypatch):
    red = np.tile(np.uint8([255, 0, 0]), (360, 640, 1))
    monkeypatch.setattr(capture.screen, "frames", lambda: [(red, (0, 0), (1920, 1080))])
    tela(janela("cima", client=(800, 0, 200, 500)), janela("video"))
    rgb = windows.grab_window("video")
    w = rgb.shape[1]
    assert rgb[:, : int(w * 0.75), 0].min() == 1 and rgb[:, int(w * 0.85):].max() == 0
    tela(janela("cima", client=(300, 0, 700, 500)), janela("video"))
    assert windows.grab_window("video") is None


# ---------- recorte ----------
def monitor(cor, x=0, y=0, w=1920, h=1080, px=(360, 640)):
    return np.tile(np.uint8(cor), (*px, 1)), (x, y), (w, h)


def test_recorte_na_posicao_certa():
    frame, pos, size = monitor([0, 0, 0])
    frame[90:180, 160:320] = 255          # em pontos: x 480..960, y 270..540
    rgb = capture.crop([(frame, pos, size)], 480, 270, 480, 270)
    assert rgb.min() == 1 and rgb.shape == (90, 160, 3) and rgb.dtype == np.float32


def test_escala_nao_muda_o_recorte():
    # monitor de 1920x1080 px em 125%: o KWin trabalha com 1536x864 pontos
    frame, pos, size = monitor([0, 0, 0], w=1536, h=864)
    frame[180:, 320:] = 255
    assert capture.crop([(frame, pos, size)], 768, 432, 768, 432).min() == 1


def test_segundo_monitor_e_janela_entre_os_dois():
    a, b = monitor([255, 0, 0]), monitor([0, 0, 255], x=1920)
    assert capture.crop([a, b], 2000, 0, 800, 600)[0, 0, 2] == 1
    assert capture.crop([a, b], 1500, 0, 1000, 600)[0, 0].tolist() == [0, 0, 1]
    assert capture.crop([a], 2000, 0, 800, 600) is None   # monitor não compartilhado
    assert capture.crop([], 0, 0, 100, 100) is None


# ---------- permissão ----------
class FakePortal:
    """open() devolve ou levanta o próximo item de results."""
    results, used, closed = [], [], 0

    def __init__(self, on_closed):
        self.on_closed = on_closed
        FakePortal.last = self

    def open(self, token=None):
        FakePortal.used.append(token)
        r = FakePortal.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return 99, [(1, (0, 0), (100, 100))], r

    def close(self):
        FakePortal.closed += 1


@pytest.fixture
def cast(monkeypatch):
    class Stream:
        def __init__(self, *a):
            self.position, self.size, self.broken = a[2], a[3], None

        def latest(self):
            return np.zeros((10, 10, 3), np.uint8)

        def error(self):
            return self.broken

        def stop(self):
            pass
    FakePortal.results, FakePortal.used, FakePortal.closed = [], [], 0
    monkeypatch.setattr(capture, "Portal", FakePortal)
    monkeypatch.setattr(capture, "MonitorStream", Stream)
    monkeypatch.setattr(capture.os, "close", lambda fd: None)
    monkeypatch.setattr(capture.bus, "later", lambda ms, fn: object())
    return capture.ScreenCast()


def wait(cast, state):
    end = time.monotonic() + 3
    while cast.state != state and time.monotonic() < end:
        time.sleep(0.005)
    assert cast.state == state


def test_codigo_de_restauracao_e_trocado_a_cada_uso(cast):
    FakePortal.results = ["um", "dois"]
    assert not cast.authorized()
    cast.frames()
    wait(cast, "on")
    assert cast.authorized() and len(cast.frames()) == 1
    cast.stop()
    cast.request()
    wait(cast, "on")
    assert FakePortal.used == [None, "um"] and config._read(cast.token_path, {})["restore_token"] == "dois"


def test_negado_nao_pergunta_de_novo_sozinho(cast):
    FakePortal.results = [capture.Denied("não"), "ok"]
    cast.request()
    wait(cast, "denied")
    cast.failed_at = -1e9
    for _ in range(5):
        assert cast.frames() == []
    assert len(FakePortal.used) == 1
    cast.retry()
    wait(cast, "on")


def test_usuario_encerra_o_compartilhamento(cast):
    FakePortal.results = ["um"]
    cast.request()
    wait(cast, "on")
    FakePortal.last.on_closed()
    assert cast.state == "stopped" and cast.frames() == [] and len(FakePortal.used) == 1


def test_erro_tenta_de_novo_depois_de_um_tempo(cast):
    FakePortal.results = [capture.PortalError("caiu"), "ok"]
    cast.request()
    wait(cast, "error")
    cast.request()
    assert cast.state == "error" and len(FakePortal.used) == 1
    cast.failed_at -= capture.ERROR_RETRY + 1
    cast.request()
    wait(cast, "on")


def test_para_sozinho_sem_uso_e_quando_o_pipewire_cai(cast):
    FakePortal.results = ["um", "dois"]
    cast.request()
    wait(cast, "on")
    cast._check()
    assert cast.state == "on"
    cast.last_use -= capture.IDLE_STOP + 1
    cast._check()
    assert cast.state == "off" and FakePortal.closed == 1
    cast.request()
    wait(cast, "on")
    cast.streams[0].broken = "o PipeWire caiu"
    cast._check()
    assert cast.state == "error"


def test_parar_enquanto_o_usuario_responde(cast, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(FakePortal, "open", lambda self, t=None: gate.wait(3) and (99, [(1, (0, 0), (9, 9))], "x"))
    cast.request()
    cast.stop()
    gate.set()
    time.sleep(0.05)
    assert cast.state == "off" and cast.streams == [] and FakePortal.closed >= 2
