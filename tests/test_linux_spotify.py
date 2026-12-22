"""Spotify no Linux: MPRIS e escolha da saída de som, sem Spotify nem PipeWire."""
import subprocess
import sys

import numpy as np
import pytest

if sys.platform == "darwin":
    pytest.skip("só no Linux", allow_module_level=True)
pytest.importorskip("gi")

from ambiluz.audio import AppNotRunning, AudioError  # noqa: E402
from ambiluz.platform.linux import audio, spotify  # noqa: E402

META = {"mpris:trackid": "/com/spotify/track/1", "xesam:title": "Música", "xesam:artist": ["Ana", "Bia"],
        "mpris:artUrl": "https://i.scdn.co/image/x"}


# ---------- MPRIS ----------
def test_estado_e_faixa():
    state, t = spotify.parse("Playing", META)
    assert (state, t.id, t.name, t.artist, t.artwork) == (
        "playing", "/com/spotify/track/1", "Música", "Ana, Bia", "https://i.scdn.co/image/x")
    assert spotify.parse("Paused", META)[0] == "paused"
    assert spotify.parse("Stopped", {}) == ("stopped", None)
    assert spotify.parse(None, None) == ("stopped", None)


class Reply:
    def __init__(self, props):
        self.unpack = lambda: (props,)


@pytest.fixture
def player(monkeypatch):
    p = spotify.Player()
    p.watching = True          # sem assinar os sinais de verdade
    p.answers, p.asked = [], 0

    def call(*a, **k):
        p.asked += 1
        r = p.answers.pop(0)
        if isinstance(r, Exception):
            raise r
        return Reply(r)
    monkeypatch.setattr(spotify.bus, "call", call)
    return p


def gerror(name):
    e = spotify.GLib.Error("x")
    e.dbus = name
    return e


def test_so_pergunta_de_novo_depois_de_refresh(player):
    player.answers = [{"PlaybackStatus": "Playing", "Metadata": META}, {"PlaybackStatus": "Paused", "Metadata": META}]
    assert player.read()[0] == player.read()[0] == "playing" and player.asked == 1
    player.read_at -= spotify.REFRESH
    assert player.read()[0] == "paused"


def test_sinal_de_mudanca_vale_na_hora(player):
    player.answers = [{"PlaybackStatus": "Playing", "Metadata": META}]
    player.read()

    class Params:
        def unpack(self):
            return spotify.PLAYER, {"PlaybackStatus": "Paused"}, []
    player._on_change(None, None, None, None, None, Params())
    assert player.changed.is_set() and player.read()[0] == "paused" and player.read()[1].name == "Música"


def test_fechado_ou_ocupado(player, monkeypatch):
    monkeypatch.setattr(spotify.bus, "error_name", lambda e: e.dbus)
    player.answers = [{"PlaybackStatus": "Playing", "Metadata": META},
                      gerror("org.freedesktop.DBus.Error.NoReply"),
                      gerror("org.freedesktop.DBus.Error.ServiceUnknown")]
    assert player.read()[0] == "playing"
    player.read_at = 0
    assert player.read() == (None, None)      # ocupado: vale o anterior
    player.read_at = 0
    assert player.read() == ("closed", None)


def test_capa_vira_pixels():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QBuffer
    from PySide6.QtGui import QColor, QImage
    img = QImage(100, 70, QImage.Format.Format_RGB32)
    img.fill(QColor(255, 0, 0))
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    img.save(b, "PNG")
    px = spotify.decode_image(b.data().data(), 47)   # largura ímpar: a linha tem sobra no fim
    assert px.shape == (47, 47, 3) and px.dtype == np.float32
    assert px[..., 0].min() > 0.99 and px[..., 1:].max() < 0.01
    with pytest.raises(ValueError):
        spotify.decode_image(b"isto nao e imagem")


# ---------- som ----------
def node(id, name, cls="Stream/Output/Audio", state="running", **props):
    return {"id": id, "type": "PipeWire:Interface:Node", "info": {
        "state": state, "props": {"node.name": name, "media.class": cls, "object.serial": id + 100, **props}}}


def link(out, into):
    return {"id": 900 + out, "type": "PipeWire:Interface:Link",
            "info": {"output-node-id": out, "input-node-id": into}}


def test_acha_a_saida_do_spotify():
    others = [node(1, "firefox"), node(2, "spotify", cls="Stream/Input/Audio"), {"id": 3, "type": "x", "info": None}]
    assert audio.find_stream(others, "spotify") is None
    assert audio.find_stream([*others, node(4, "audio-src", **{"application.name": "Spotify"})], "spotify") == (4, 104)
    # duas saídas: a que está tocando
    assert audio.find_stream([node(5, "spotify"), node(6, "spotify", state="idle")], "spotify") == (5, 105)


@pytest.fixture
def pw(monkeypatch):
    """pw-record trocado por um cat; o PipeWire é uma lista de objetos."""
    class Pw:
        objects, commands = [], []
        linked_to = 4
    p = Pw()
    p.commands = []
    real = subprocess.Popen

    def popen(cmd, **k):
        import json
        p.commands.append(cmd)
        name = json.loads(cmd[cmd.index("--properties") + 1])["node.name"]
        p.objects = [*p.objects, node(50, name, cls="Stream/Input/Audio"), link(p.linked_to, 50)]
        return real([sys.executable, "-c", "import sys,time;sys.stdout.buffer.write(b'\\0\\0\\x80\\x3f'*4000);"
                     "sys.stdout.flush();time.sleep(0.3)"], **k)
    monkeypatch.setattr(audio.subprocess, "Popen", popen)
    monkeypatch.setattr(audio, "dump", lambda: p.objects)
    monkeypatch.setattr(audio, "NOT_FOUND_WAIT", 0)
    return p


def test_sem_spotify_o_gravador_nem_comeca(pw):
    pw.objects = [node(1, "firefox"), node(2, "mic", cls="Audio/Source")]
    with pytest.raises(AppNotRunning):
        audio.AppAudio("spotify").start()
    assert pw.commands == []


def test_origem_errada_encerra(pw):
    pw.objects, pw.linked_to = [node(4, "spotify"), node(2, "mic", cls="Audio/Source")], 2
    a = audio.AppAudio("spotify")
    with pytest.raises(AudioError):
        a.start()
    assert a.process is None


def test_le_o_som_e_percebe_o_fim(pw):
    pw.objects = [node(4, "spotify")]
    a = audio.AppAudio("spotify")
    a.start()
    cmd = " ".join(pw.commands[0])
    assert "--target 104" in cmd and '"node.dont-fallback": true' in cmd and '"node.dont-reconnect": true' in cmd
    import time
    end = time.monotonic() + 3
    while a.last_t == 0 and time.monotonic() < end:
        time.sleep(0.005)
    x, t = a.latest(100)
    assert t > 0 and x.min() == x.max() == 1.0
    while a.started and time.monotonic() < end:   # o processo terminou: vale como parado há muito tempo
        time.sleep(0.01)
    assert a.started == a.last_t == 0.0
    a.stop()
