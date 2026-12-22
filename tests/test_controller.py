"""O controlador com as threads de verdade e lâmpadas simuladas."""
import queue
import threading
import time
import types

import pytest

from ambiluz import bulb, config, controller, discovery, manual, music, runner, spotify
from ambiluz.engine import led_hue


class FakeBulb:
    def __init__(self, lid, info, log):
        self.id, self.log, self.lock = lid, log, threading.RLock()
        self.ip, self.version, self.last_error = info.get("ip"), info.get("version"), None

    def connect(self, attempts=3):
        if self.id in FakeBulb.offline:
            raise ConnectionError("desligada")

    def state(self):
        return {"on": True, "mode": "white", "v": 0.5, "kelvin": 4000}

    def __getattr__(self, name):   # qualquer comando só fica registrado
        return lambda *a, **k: self.log.append((self.id, name, *a))


class FakeView(controller.View):
    def __init__(self):
        self.jobs, self.alerts, self.welcomed = queue.Queue(), [], 0
        self.post = self.jobs.put

    def alert(self, title, text):
        self.alerts.append(text)

    def welcome(self):
        self.welcomed += 1

    def until(self, cond, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            while not self.jobs.empty():
                self.jobs.get()()
            if cond():
                return True
            time.sleep(0.01)
        return False


@pytest.fixture
def ctl(monkeypatch):
    log = []
    FakeBulb.offline = set()
    for mod in (manual, runner, music, bulb):
        monkeypatch.setattr(mod, "make_light", lambda lid, info: FakeBulb(lid, info, log))
    monkeypatch.setattr(runner, "find_target", lambda sources: None)
    capture = types.SimpleNamespace(state="ok", asked=0)
    monkeypatch.setattr(controller, "capture_state", lambda: capture.state)
    monkeypatch.setattr(controller, "prepare_capture", lambda retry=False: setattr(capture, "asked", capture.asked + 1))
    monkeypatch.setattr(spotify._app, "now_playing", lambda: ("paused", None))
    monkeypatch.setattr(discovery, "scan_wiz", lambda *a, **k: {})
    monkeypatch.setattr(discovery, "scan_tuya", lambda *a, **k: {"a": {"ip": "1.1.1.1", "version": "3.3"}})
    config.save_cloud_devices([{"id": i, "key": "k", "name": n, "category": "dj", "room": r}
                               for i, n, r in (("a", "Abajur", "Sala"), ("b", "Teto", ""))])
    discovery.discover()
    c = controller.Controller(FakeView())
    c.log, c.capture = log, capture
    yield c
    c.shutdown()


def card(c, lid):
    return next(x for x in c.cards() if x["id"] == lid)


def test_escolher_cor_e_branco(ctl):
    config.update_light("a", enabled=False)
    ctl.cfg = config.load()
    ctl.pick_colour(38, 1.0)
    assert ctl.view.until(lambda: ("a", "set_colour", led_hue(38), 1.0, 0.8) in ctl.log)
    assert card(ctl, "a")["status"] == "Âmbar · 80%"
    c = ctl.controls()
    assert (c["colour"], c["white"], c["tab"], c["mode"]) == ((38.0, 1.0), None, "colour", "fixed")
    ctl.pick_white(4000)
    assert ctl.view.until(lambda: ("a", "set_white", 0.8, 4000) in ctl.log)
    assert ctl.controls()["white"] == 4000 and config.load()["lights"]["a"]["manual"]["mode"] == "white"


def test_seguir_o_video_ate_a_luz_fixa(ctl):
    assert ctl.mode("a") == "video"   # respondeu na busca: já vem ligada no vídeo
    ctl._start_video()
    assert ctl.view.until(lambda: ctl.runner.running)
    assert card(ctl, "a")["status"] == "Esperando vídeo" and ctl.status().kind == "waiting"
    ctl.pick_level(0.4)   # no vídeo, é o limite de brilho desta lâmpada
    assert config.load()["lights"]["a"]["video_cap"] == 0.4 and ctl.mode() == "video"
    ctl.pick_colour(120, 1.0)   # escolher uma cor tira do vídeo; era a última: o runner para
    assert ctl.runner is None and ctl.mode() == "fixed"
    assert ctl.view.until(lambda: any(x[1] == "set_colour" for x in ctl.log))


def test_video_e_spotify_sao_exclusivos(ctl):
    ctl.set_music(True)
    assert ctl.mode() == "music" and not config.load()["lights"]["a"]["enabled"]
    assert ctl.view.until(lambda: ctl.music.active and ctl.music.state == "paused" and not ctl.music.light("a")[1])
    assert card(ctl, "a")["status"] == "♪ Spotify pausado"
    ctl.set_follow(True)
    assert ctl.mode() == "video" and ctl.view.until(lambda: not ctl.music.active)


def test_preset_de_ponta_a_ponta(ctl):
    ctl._start_video()
    ctl.view.until(lambda: ctl.runner.running)
    ctl.pick_preset("oceano")   # sai do vídeo e começa a se mexer
    assert ctl.mode() == "preset" and ctl.runner is None and not config.load()["lights"]["a"]["enabled"]
    sent = lambda: [x[2:] for x in ctl.log if x[:2] == ("a", "set_hsv")]
    assert ctl.view.until(lambda: len(sent()) > 2)
    assert all(150 < h < 250 for h, _, _ in sent())
    assert card(ctl, "a")["status"] == "✦ Oceano" and ctl.status().kind == "preset"
    assert ctl.controls()["tab"] == "preset"
    ctl.pick_level(0.3)         # o brilho é o teto do preset, que continua
    n = len(sent())
    assert ctl.mode() == "preset" and ctl.view.until(lambda: len(sent()) > n + 2) and sent()[-1][2] <= 0.3
    bulb_light = ctl.presets.lights["a"]
    ctl.pick_preset("lareira")  # troca sem reconectar
    assert ctl.view.until(lambda: sent()[-1][0] < 40) and ctl.presets.lights["a"] is bulb_light
    ctl.pick_white(4000)        # escolher uma luz encerra o preset
    assert ctl.mode() == "fixed" and ctl.view.until(lambda: not ctl.presets.active)
    assert ctl.view.until(lambda: ctl.log[-1][1] != "set_hsv" and ("a", "set_white", 0.3, 4000) in ctl.log)
    n = len(sent())
    time.sleep(0.2)
    assert len(sent()) == n     # nada mais mexe na lâmpada


def test_preset_desliga_com_outro_clique_ou_modo(ctl):
    ctl.pick_preset("vela")
    ctl.pick_preset("vela")
    assert ctl.mode() == "fixed" and ctl.view.until(lambda: not ctl.presets.active)
    ctl.pick_preset("vela")
    ctl.set_music(True)
    assert ctl.mode() == "music" and ctl.view.until(lambda: ctl.music.active and not ctl.presets.active)
    ctl.pick_preset("neon")
    assert ctl.mode() == "preset" and ctl.view.until(lambda: ctl.presets.active and not ctl.music.active)
    ctl.set_follow(True)
    assert ctl.mode() == "video" and ctl.view.until(lambda: not ctl.presets.active)
    assert config.load()["lights"]["a"]["preset"] is None


def test_preset_volta_ao_abrir_e_nome_desconhecido_e_ignorado(ctl):
    config.update_light("a", enabled=False, preset="arco_iris")
    ctl.cfg = config.load()
    ctl.start()
    assert ctl.view.until(lambda: ctl.presets.light("a")[0])
    ctl.toggle_power("a")
    assert ctl.mode("a") == "fixed" and ctl.view.until(lambda: ("a", "set_power", False) in ctl.log)
    ctl.cfg = config.update_light("a", preset="de_outra_versao")
    assert ctl.mode("a") == "fixed" and card(ctl, "a")


def test_apagar_tira_do_video(ctl):
    ctl._start_video()
    ctl.view.until(lambda: ctl.runner.running)
    ctl.toggle_power("a")
    assert ctl.mode("a") == "fixed" and card(ctl, "a")["status"] == "Desligada"
    assert ctl.view.until(lambda: ("a", "set_power", False) in ctl.log)


def test_apagar_e_acender_todas(ctl):
    ctl.toggle_all()
    assert not ctl.any_on() and ctl.view.until(lambda: ("b", "set_power", False) in ctl.log)
    ctl.toggle_all()
    assert ctl.any_on() and ctl.view.until(lambda: ("b", "set_power", True) in ctl.log)


def test_nenhuma_lampada_responde(ctl):
    FakeBulb.offline = {"a", "b"}
    ctl._start_video()
    end = time.monotonic() + 5
    while not ctl.failed and time.monotonic() < end:
        time.sleep(0.01)
    ctl.tick()
    assert ctl.runner is None and "Não consegui falar" in ctl.view.alerts[0]


def test_video_na_tela_manda_cor(ctl, monkeypatch):
    import numpy as np
    monkeypatch.setattr(runner, "find_target", lambda sources: (1, "Stremio", False))
    monkeypatch.setattr(runner, "grab_window", lambda wid: np.tile(np.float32([1, 0, 0]), (90, 160, 1)))
    ctl._start_video()
    assert ctl.view.until(lambda: any(x[1] == "set_hsv" for x in ctl.log))
    assert ctl.status().kind == "video" and "Stremio" in ctl.status().text
    assert card(ctl, "a")["status"] == "▶ Stremio" and card(ctl, "a")["rgb"][0] == 1.0


def test_permissao_da_tela_negada(ctl):
    ctl._start_video()
    ctl.view.until(lambda: ctl.runner.running)
    ctl.capture.state = "denied"
    assert ctl.status().kind == "warning" and "permissão" in ctl.status().text and ctl.capture_blocked
    ctl.retry_capture()
    assert ctl.capture.asked == 1


def test_pede_a_permissao_ao_ligar_o_video(ctl):
    ctl.set_follow(False)
    assert ctl.capture.asked == 0
    ctl.set_follow(True)
    assert ctl.capture.asked == 1


def test_renomear_comodo_e_posicao(ctl):
    ctl.rename("  ")
    ctl.rename(" Luminária ")
    ctl.change_room("Escritório")
    ctl.pick_position("left")
    c = ctl.controls()
    assert (c["name"], c["room"], c["position"]) == ("Luminária", "Escritório", "left")


def test_busca_avisa_o_resultado(ctl):
    ctl.search()
    assert ctl.view.until(lambda: ctl.view.alerts)
    assert "Na rede: Abajur" in ctl.view.alerts[0] and "Não responderam" in ctl.view.alerts[0]
    assert card(ctl, "b")["status"] == "Sem resposta"


def test_login_durante_a_busca_nao_se_perde(ctl, monkeypatch):
    linked = []
    monkeypatch.setattr(controller.cloud_qr, "link_account",
                        lambda s: linked.append(s) or discovery.discover(use_cloud=False))
    ctl.search(silent=True)
    ctl.link_session("sessão")
    assert linked == [] and ctl.view.until(lambda: ctl.view.alerts) and linked == ["sessão"]


def test_ajustes_sao_salvos(ctl):
    ctl.set_speed("cinema")
    ctl.set_brightness_mode("fixed")
    ctl.set_source("fullscreen", True)
    ctl.set_dark_off(False)
    cfg = config.load()
    assert (cfg["profile"], cfg["brightness_mode"], cfg["sources"]["fullscreen"], cfg["dark_off"]) == (
        "cinema", "fixed", True, False)


def test_sem_nada_configurado_oferece_o_login(monkeypatch, ctl):
    config.save({**config.load(), "lights": {}})
    config.save_cloud_devices([])
    monkeypatch.setattr(discovery, "scan_tuya", lambda *a, **k: {})
    c = controller.Controller(FakeView())
    assert c.controls() is None and c.cards() == []
    c.search(silent=True)
    assert c.view.until(lambda: c.view.welcomed == 1)
