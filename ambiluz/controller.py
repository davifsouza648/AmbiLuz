"""Estado e regras do AmbiLuz, sem interface: o que cada lâmpada está fazendo, a troca entre
vídeo, Spotify, preset e luz fixa, a busca na rede e os ajustes.

Os métodos públicos são chamados na thread da interface e não bloqueiam (menos shutdown).
O que demora roda em outras threads e volta por view.post(). A interface chama tick() de
tempos em tempos e redesenha com cards(), controls() e status().

Por enquanto só o app do Linux usa; o do Mac (app.py) tem estas regras dentro dele."""
from __future__ import annotations

import colorsys
import threading
import time
from dataclasses import dataclass

from . import cloud_key, cloud_qr, config, discovery
from .capture import capture_state, prepare_capture
from .engine import led_hue, screen_hue
from .labels import SPOTIFY_CARD, SPOTIFY_STATUS, colour_name, kelvin_rgb, plural, short, white_name
from .manual import ManualControl
from .music import MusicRunner
from .presets import PRESETS, PresetRunner
from .runner import AmbiRunner, identify_offline

READ_EVERY = 15       # s mínimos entre leituras do estado das lâmpadas ao abrir a janela
RESTART_DELAY = 2.5   # s para as lâmpadas soltarem a conexão antes de religar o vídeo
UNKNOWN_RGB = (1.0, 0.85, 0.6)
CAPTURE_PROBLEM = {"denied": "Sem permissão para ver a tela", "stopped": "O compartilhamento da tela foi encerrado",
                   "error": "Não consegui capturar a tela, tentando de novo…"}


class View:
    """O que a interface oferece ao controlador. Tudo, menos post(), é chamado na thread dela."""

    def post(self, fn):
        """Agenda fn na thread da interface. Pode ser chamado de qualquer thread."""
        raise NotImplementedError

    def alert(self, title: str, text: str):
        """Mostra um aviso, sem travar."""

    def welcome(self):
        """Nenhuma lâmpada e nenhuma conta: oferece o login."""


@dataclass(frozen=True)
class Status:
    kind: str     # idle | waiting | connecting | video | dark | music | preset | warning
    text: str
    rgb: tuple | None = None   # a cor que o vídeo ou o preset está mandando


class Controller:
    def __init__(self, view: View):
        self.view = view
        self.cfg = config.load()
        self.runner: AmbiRunner | None = None
        self.failed = None
        self.online = None      # ids que responderam na última busca (None = ainda não buscou)
        self.searching = False
        self.next_search = None  # login feito durante uma busca: roda depois dela
        self.live = {}          # id -> último estado conhecido {on, mode, h (LED), s, v, kelvin, error}
        self.last_read = 0.0
        self.closed = False
        self.selected = None
        self.manual = ManualControl(
            runner=lambda: self.runner,
            follows=lambda lid: bool(self.cfg["lights"].get(lid, {}).get("enabled")),
            on_result=lambda lid, e: self._post(lambda: self._manual_result(lid, e)),
            on_state=lambda lid, st, act: self._post(lambda: self._manual_state(lid, st, act)),
            on_learned=lambda lid, ip, v: self._post(lambda: self._learned(lid, ip, v)))
        self.music = MusicRunner(on_error=lambda problem: self._post(lambda: self._music_problem(problem)))
        self.presets = PresetRunner()
        self.select(self.cfg.get("selected"))

    def start(self):
        """Procura as lâmpadas e volta a fazer o que cada uma fazia: vídeo, Spotify ou preset."""
        need_cloud = not config.load_cloud_devices() or any(
            l.get("type") == "tuya" and "room" not in l for l in self.cfg["lights"].values())
        self.search(silent=True, use_cloud=need_cloud)
        self._once(1, self._start_video)
        self._once(1, lambda: [self._drive(lid) for lid in self.controllable() if self.mode(lid) in ("music", "preset")])

    def shutdown(self):
        """Devolve as lâmpadas à luz normal e fecha tudo. Bloqueia por alguns segundos."""
        self.closed = True
        r, self.runner = self.runner, None
        if r:
            r.stop()
            self._save_learned(r)
        self.music.stop()
        self.presets.stop()
        self.manual.release()

    # ---------- utilidades ----------
    def _post(self, fn):
        self.view.post(fn)

    def _once(self, delay, fn):
        t = threading.Timer(delay, lambda: self._post(lambda: None if self.closed else fn()))
        t.daemon = True
        t.start()

    @staticmethod
    def _thread(fn):
        threading.Thread(target=fn, daemon=True).start()

    def _set(self, key, value):
        self.cfg[key] = value
        config.update(**{key: value})
        if self.runner:
            self.runner.cfg[key] = value

    def controllable(self) -> dict:
        """Lâmpadas que dá para comandar (Tuya precisa da chave)."""
        return {k: v for k, v in self.cfg["lights"].items() if v.get("type") == "wiz" or v.get("key")}

    def light(self, lid=None) -> dict:
        return self.cfg["lights"].get(lid or self.selected)

    def mode(self, lid=None) -> str:
        """O que a lâmpada está fazendo: "video", "music", "preset" ou "fixed" (luz fixa)."""
        l = self.light(lid)
        return ("video" if l.get("enabled") else "music" if l.get("music")
                else "preset" if l.get("preset") in PRESETS else "fixed")

    def tick(self):
        """Chamado pela interface algumas vezes por segundo."""
        if self.failed:
            err, self.failed = self.failed, None
            self.runner = None
            self.view.alert("AmbiLuz", "Não consegui falar com nenhuma lâmpada que segue o vídeo.\n\n"
                            "Elas estão ligadas no interruptor e na mesma rede do computador? Para tentar de "
                            f"novo, desligue e ligue Seguir o vídeo.\n\nDetalhe: {err}")

    # ---------- o que a interface mostra ----------
    def select(self, lid):
        lights = self.controllable()
        if lid not in lights:
            lid = next(iter(lights), None)
        self.selected = lid
        if self.cfg.get("selected") != lid:
            self._set("selected", lid)

    def controls(self) -> dict | None:
        """Estado dos controles da lâmpada escolhida, ou None sem lâmpada.

        colour (h, s) e white (kelvin) só vêm quando são o que a lâmpada mostra agora."""
        l = self.light()
        if l is None:
            return None
        mode, m, live = self.mode(), l["manual"], self.live.get(self.selected, {})
        if mode == "video":
            same, level = False, float(l.get("video_cap", 1.0))
        elif mode == "music":  # a luz com o Spotify parado; tocando, o brilho é o das batidas
            same, level = True, m["v"]
        elif mode == "preset":  # o brilho é o máximo do preset
            same, level = False, m["v"]
        else:
            same = not live.get("mode") or live.get("mode") == m["mode"]
            if same and m["mode"] == "colour" and live.get("h") is not None:
                same = abs((screen_hue(live["h"]) - m["h"] + 180) % 360 - 180) < 4
            if same and m["mode"] == "white" and live.get("kelvin"):
                same = abs(live["kelvin"] - m["kelvin"]) < 150
            level = live.get("v", m["v"]) if same else m["v"]
        return {"id": self.selected, "name": l.get("name") or self.selected, "room": l.get("room", ""),
                "mode": mode, "level": level, "position": l.get("position", "full"),
                "colour": (m["h"], m["s"]) if same and m["mode"] == "colour" else None,
                "white": m["kelvin"] if same and m["mode"] == "white" else None,
                "preset": l["preset"] if mode == "preset" else None,
                "tab": "preset" if mode == "preset" else live["mode"] if live.get("mode") in ("colour", "white") else m["mode"]}

    def cards(self) -> list[dict]:
        return [self._card(lid, l) for lid, l in self.controllable().items()]

    def _card(self, lid, l):
        r, live = self.runner, self.live.get(lid, {})
        on = live.get("on", True)
        rgb = status = None
        follows = bool(l.get("enabled"))
        music = l.get("music") and not follows
        if music:
            m, mr, on = l["manual"], self.music, True
            sent, err = mr.light(lid)
            if sent:  # a cor ao vivo (da capa do álbum, com o Spotify tocando)
                rgb = colorsys.hsv_to_rgb(screen_hue(sent[0]) / 360, sent[1], 1.0)
            else:
                rgb = (colorsys.hsv_to_rgb(m["h"] / 360, m["s"], 1.0) if m["mode"] == "colour"
                       else kelvin_rgb(m["kelvin"]))
            if err:
                status = "♪ Conectando…" if err == "conectando" else "Sem resposta"
            elif mr.state == "playing":
                status = f"♪ {mr.track.name}" if mr.track else "♪ Spotify tocando"
            else:
                status = SPOTIFY_CARD.get(mr.state, "♪ Spotify")
        elif self.mode(lid) == "preset":
            on, (sent, err) = True, self.presets.light(lid)
            h, s, _ = sent or (*PRESETS[l["preset"]].stops[0][:2], 1.0)
            rgb = colorsys.hsv_to_rgb((screen_hue(h) if sent else h) / 360, s, 1.0)
            status = (f"✦ {PRESETS[l['preset']].name}" if not err else "Conectando…" if err == "conectando"
                      else "Sem resposta")
        elif follows and r:
            c = r.light_colour(lid)
            if c:
                h, s, v, on = c
                rgb = colorsys.hsv_to_rgb(screen_hue(h) / 360, s, 1.0)
                status = f"▶ {r.watching}"
            elif not r.running:
                status = "Conectando…"
            else:
                active, _ = r.light(lid)
                status = "Esperando vídeo" if active else "Sem resposta"
        elif follows:
            status = "Segue o vídeo · sem resposta"
        if rgb is None:
            mode = live.get("mode")
            if mode == "colour":
                h = screen_hue(live.get("h", 0))
                rgb, desc = colorsys.hsv_to_rgb(h / 360, live.get("s", 1), 1.0), colour_name(h, live.get("s", 1))
            elif mode == "white":
                rgb, desc = kelvin_rgb(live.get("kelvin", 2700)), white_name(live.get("kelvin", 2700))
            else:
                rgb, desc = UNKNOWN_RGB, "Cena do app" if mode == "scene" else "Ligada"
            if status is None:
                if not on:
                    status = "Desligada"
                elif "v" in live and mode in ("colour", "white"):
                    status = f"{desc} · {max(1, round(live['v'] * 100))}%"
                else:
                    status = desc
        if live.get("error") and self.mode(lid) not in ("music", "preset") and not (follows and r and r.running):
            status = "Sem resposta"
        return {"id": lid, "name": l.get("name") or lid, "room": l.get("room", ""), "status": status,
                "on": bool(on), "rgb": tuple(round(x, 3) for x in rgb), "selected": lid == self.selected}

    def any_on(self) -> bool:
        return any(self.live.get(k, {}).get("on", True) for k in self.controllable())

    def status(self) -> Status:
        r, m = self.runner, self.music
        if r and r.running and r.watching:
            if r.errors:
                return Status("warning", "Uma lâmpada não responde, tentando de novo…")
            if r.drm_warning:
                return Status("warning", f"{r.watching}: tela preta (vídeo protegido contra captura)")
            if r.dark:
                return Status("dark", f"{r.watching}: cena escura, lâmpadas apagadas")
            h, s, v = r.current
            return Status("video", f"Sincronizando com {r.watching} · {self._count(r)}",
                          colorsys.hsv_to_rgb(h / 360, s, max(v, 0.25)))
        if m.active and m.state == "playing":
            t = m.track
            song = f"♪ {short(t.name)} — {short(t.artist)}" if t else "♪ Spotify"
            return Status("music", song + {"canvas": " · cores do Canvas",
                                           "capa": " · cores da capa"}.get(m.source, ""))
        if r and not r.running:
            return Status("connecting", "Conectando às lâmpadas…")
        if r:
            if r.errors:
                return Status("warning", "Uma lâmpada não responde, tentando de novo…")
            if capture_state() != "ok":
                return Status("warning", CAPTURE_PROBLEM[capture_state()])
            return Status("waiting", f"Esperando um vídeo · {self._count(r)}")
        moving = [lid for lid in self.controllable() if self.mode(lid) == "preset"]
        if moving:
            names = dict.fromkeys(PRESETS[self.light(lid)["preset"]].name for lid in moving)
            lid = self.selected if self.selected in moving else moving[0]
            return Status("preset", "✦ " + ", ".join(names), self._card(lid, self.light(lid))["rgb"])
        if m.active:
            return Status("idle", SPOTIFY_STATUS.get(m.state, "Esperando o Spotify"))
        return Status("idle", "Nenhuma lâmpada no vídeo, no Spotify ou num preset")

    @staticmethod
    def _count(r):
        on, off = r.names()
        return plural(len(on), "lâmpada", "lâmpadas") + (f", {len(off)} sem resposta" if off else "")

    def _readable(self):
        """Lâmpadas cujo estado dá para ler (a música e os presets estão com a conexão das deles)."""
        return {k: v for k, v in self.controllable().items() if self.mode(k) not in ("music", "preset")}

    def opened(self):
        """A janela abriu: lê de novo o estado das lâmpadas."""
        if time.monotonic() - self.last_read > READ_EVERY:
            self.last_read = time.monotonic()
            self.manual.read_state(self._readable())

    # ---------- luz fixa ----------
    def _send(self, lid, action):
        """Manda um comando para a lâmpada e já mostra no cartão."""
        if action[0] != "power":
            self._detach(lid)
        self.manual.send(lid, self.light(lid), action)
        self._manual_state(lid, None, action)

    def _detach(self, lid):
        """Tira a lâmpada do vídeo, da música e do preset, sem mudar a luz dela."""
        mode = self.mode(lid)
        if mode == "video":
            self._unfollow(lid, apply=False)
        elif mode in ("music", "preset"):
            self._undrive(lid)

    def _apply_fixed(self, lid):
        m = self.light(lid)["manual"]
        if m["mode"] == "colour":
            self._send(lid, ("colour", led_hue(m["h"]), m["s"], m["v"]))
        else:
            self._send(lid, ("white", m["v"], m["kelvin"]))

    def _set_fixed(self, **values):
        """Muda a luz escolhida da lâmpada. Na música, ela continua pulsando com a nova luz."""
        lid = self.selected
        self.cfg = config.update_light(lid, manual={**self.light(lid)["manual"], **values})
        if self.mode(lid) == "music":
            self.music.set_base(lid, self._base(lid))
        else:
            self._apply_fixed(lid)

    def pick_colour(self, h, s):
        self._set_fixed(mode="colour", h=float(h), s=float(s))

    def pick_white(self, kelvin):
        self._set_fixed(mode="white", kelvin=int(kelvin))

    def pick_level(self, v):
        v = max(0.01, min(1.0, float(v)))
        if self.mode() == "video":  # o controle é o brilho desta lâmpada no vídeo
            self.cfg = config.update_light(self.selected, video_cap=v)
            if self.runner:
                self.runner.set_light_value(self.selected, "video_cap", v)
        elif self.mode() == "preset":  # o brilho máximo do preset, que continua
            lid = self.selected
            self.cfg = config.update_light(lid, manual={**self.light(lid)["manual"], "v": v})
            self.presets.set_base(lid, self._base(lid))
        else:  # luz fixa; na música, o brilho das batidas
            self._set_fixed(v=v)

    def toggle_power(self, lid):
        self.select(lid)
        on = not self._is_on(lid)
        if not on:  # apagar uma lâmpada do vídeo, da música ou de um preset: ela sai de lá
            self._detach(lid)
        self._send(lid, ("power", on))

    def _is_on(self, lid):
        return self.live.get(lid, {}).get("on", True)

    def toggle_all(self):
        on = not self.any_on()
        for lid in self.controllable():
            if not on:
                self._detach(lid)
            self._send(lid, ("power", on))

    # ---------- seguir o vídeo ----------
    def set_follow(self, on):
        lid = self.selected
        if not on:
            self._unfollow(lid, apply=True)
            return
        if self.mode(lid) != "video":
            self._detach(lid)
        self.cfg = config.update_light(lid, enabled=True)
        prepare_capture(retry=True)   # pede a permissão agora, e não no meio do primeiro vídeo
        if not self.runner:
            self._start_video()
            return
        info, r = self.light(lid), self.runner

        def add():
            self.manual.wait_hold()      # a música largar a lâmpada
            self.manual.release(lid)     # a sincronização abre a conexão dela
            r.add_light(lid, info)
        self._thread(add)

    @property
    def capture_blocked(self) -> bool:
        """Falta a permissão para ver a tela: a interface oferece "Tentar de novo"."""
        return self.runner is not None and capture_state() in ("denied", "stopped")

    def retry_capture(self):
        prepare_capture(retry=True)

    def _unfollow(self, lid, apply):
        self.cfg = config.update_light(lid, enabled=False)
        if self.runner and not config.is_configured(self.cfg):
            self._stop_runner()  # ninguém mais segue o vídeo
        if apply:
            self._apply_fixed(lid)

    def _start_video(self):
        """Liga a sincronização se alguma lâmpada segue o vídeo (ela fica esperando um vídeo)."""
        if self.runner:
            return
        self.cfg = config.load()
        if not config.is_configured(self.cfg):
            return
        r = self.runner = AmbiRunner(self.cfg)
        self._thread(lambda: self._connect_runner(r))

    def _connect_runner(self, runner):
        try:
            self.manual.wait_hold()   # a música largar as lâmpadas
            self.manual.release()     # a sincronização abre as próprias conexões
            runner.start()
            if runner is not self.runner:  # desligaram enquanto conectava
                runner.stop()
                return
            self._save_learned(runner)
        except Exception as e:
            if runner is self.runner:
                self.failed = str(e)

    @staticmethod
    def _save_learned(runner):
        for lid, (ip, ver) in list(runner.learned.items()):
            config.update_light(lid, ip=ip, version=ver)

    def _stop_runner(self):
        r, self.runner = self.runner, None
        done = threading.Event()
        self.manual.hold_until(done)  # a luz manual espera as lâmpadas voltarem ao normal

        def stop():
            try:
                r.stop()
                self._save_learned(r)
            finally:
                done.set()
        self._thread(stop)

    def restart_video(self):
        if self.runner:
            self._stop_runner()
            self._once(RESTART_DELAY, self._start_video)

    # ---------- Spotify e presets: têm a própria conexão com a lâmpada ----------
    def _base(self, lid):
        """A luz escolhida: a da lâmpada quando a música ou o preset termina."""
        m = self.light(lid)["manual"]
        return {"mode": m["mode"], "h": led_hue(m["h"]), "s": m["s"], "kelvin": m["kelvin"], "v": m["v"]}

    def set_music(self, on):
        lid = self.selected
        if not on:
            if self.mode(lid) == "music":
                self._undrive(lid)
            return
        if self.mode(lid) != "music":
            self._detach(lid)
        self.cfg = config.update_light(lid, music=True)
        self._drive(lid)

    def pick_preset(self, key):
        """Liga um preset na lâmpada escolhida; o que já está ligado, desliga."""
        lid, current = self.selected, self.mode()
        if current == "preset" and self.light(lid)["preset"] == key:
            self._undrive(lid)
            return
        if current != "preset":
            self._detach(lid)
        self.cfg = config.update_light(lid, preset=key)
        if current == "preset":
            self.presets.set_preset(lid, key)   # troca sem reconectar
        self._drive(lid)

    def _drive(self, lid):
        """Entrega a lâmpada para a música ou para o preset."""
        mode, info, base, r = self.mode(lid), self.light(lid), self._base(lid), self.runner
        live = self.live.setdefault(lid, {})
        live["on"] = True
        live.pop("error", None)

        def work():
            self.manual.wait_hold()  # quem estava com a lâmpada terminar de largar
            if self.mode(lid) != mode:
                return               # já mudaram de ideia
            if r:
                b = r.remove_light(lid)
                if b is not None:
                    b.close()
            self.manual.release(lid)
            if mode == "music":
                self.music.add(lid, info, base)
            else:
                self.presets.add(lid, info, base, self.light(lid).get("preset") or info["preset"])
            if self.mode(lid) != mode:   # mudaram enquanto conectava
                (self.music if mode == "music" else self.presets).remove(lid)
        self._thread(work)

    def _undrive(self, lid):
        """Para a música ou o preset; a lâmpada fica com a luz escolhida."""
        driver = self.music if self.mode(lid) == "music" else self.presets
        self.cfg = config.update_light(lid, music=False, preset=None)
        b = self._base(lid)
        done = threading.Event()
        self.manual.hold_until(done)  # comandos manuais esperam a lâmpada ficar livre

        def work():
            try:
                driver.remove(lid)
            finally:
                done.set()
        self._thread(work)
        self._manual_state(lid, None, ("colour", b["h"], b["s"], b["v"]) if b["mode"] == "colour"
                           else ("white", b["v"], b["kelvin"]))

    def _music_problem(self, problem):
        self.view.alert("AmbiLuz", "As lâmpadas estão nas cores da música, mas não pulsam: não consegui ouvir o "
                        "som do Spotify." if problem == "audio" else "Não consegui ler o que o Spotify está tocando.")

    # ---------- lâmpada ----------
    def pick_position(self, pos):
        self.cfg = config.update_light(self.selected, position=pos)
        if self.runner:
            self.runner.set_position(self.selected, pos)

    def identify(self):
        """Pisca a lâmpada escolhida."""
        lid = self.selected
        if self.runner and self.runner.identify(lid) or self.music.identify(lid) \
                or self.presets.identify(lid):
            return
        info = self.light(lid)

        def work():
            try:
                self.manual.release(lid)  # a Tuya não gosta de duas conexões ao mesmo tempo
                identify_offline(lid, info)
            except Exception as e:
                msg = str(e)
                self._post(lambda: self.view.alert("AmbiLuz", f"Não consegui piscar {info.get('name')}.\n\n{msg}"))
        self._thread(work)

    def rename(self, name):
        if name.strip():
            self.cfg = config.update_light(self.selected, name=name.strip(), name_user=True)

    def change_room(self, room):
        self.cfg = config.update_light(self.selected, room=room.strip(), room_user=True)

    # ---------- respostas das lâmpadas ----------
    def _manual_result(self, lid, error):
        live = self.live.setdefault(lid, {})
        if error:
            print(f"[AmbiLuz] {(self.light(lid) or {}).get('name', lid)}: {error}", flush=True)
            live["error"] = str(error)
        else:
            live.pop("error", None)

    def _manual_state(self, lid, state, action):
        live = self.live.setdefault(lid, {})
        if state:
            live.update(state)
        elif action:
            kind = action[0]
            if kind == "power":
                live["on"] = bool(action[1])
            elif kind == "colour":
                live.update(on=True, mode="colour", h=action[1], s=action[2], v=action[3])
            elif kind == "white":
                live.update(on=True, mode="white", v=action[1], kelvin=action[2])

    def _learned(self, lid, ip, version):
        self.cfg = config.update_light(lid, ip=ip, version=version)

    # ---------- busca e conta ----------
    def search(self, silent=False, use_cloud=True):
        """Procura lâmpadas na rede. silent: só avisa se não houver nada configurado."""
        self._run_search(lambda: discovery.discover(use_cloud=use_cloud), silent)

    def link_session(self, session):
        """Depois do login por QR code: baixa as chaves e procura as lâmpadas."""
        self._run_search(lambda: cloud_qr.link_account(session), silent=False)

    def link_access_id(self, access_id, secret):
        self._run_search(lambda: cloud_key.link_account(access_id, secret), silent=False,
                         hint="\n\nConfira o data center do projeto, se a conta Smart Life foi vinculada e se as "
                              "lâmpadas aparecem na aba Devices.")

    def _run_search(self, search, silent, hint=""):
        if self.searching:
            if not silent:
                self.next_search = (search, silent, hint)
            return
        self.searching = True

        def work():
            try:
                report = search()
            except Exception as e:
                report = {"error": str(e) + hint}
            self._post(lambda: self._search_done(report, silent))
        self._thread(work)

    def _search_done(self, report, silent):
        self.searching = False
        if self.next_search:
            queued, self.next_search = self.next_search, None
            self._run_search(*queued)
            return
        self.cfg = config.load()
        if "error" not in report:
            self.online = report["online"]
            for lid in self.cfg["lights"]:
                if lid not in self.online:
                    self.live.setdefault(lid, {})["error"] = "não respondeu na busca"
        self.select(self.selected)
        self.last_read = time.monotonic()
        self.manual.read_state({k: v for k, v in self._readable().items() if k in (self.online or ())})
        if silent:
            if not self.cfg["lights"] and not discovery.has_account():
                self.view.welcome()
            return
        if "error" in report:
            self.view.alert("AmbiLuz", f"A busca falhou: {report['error']}")
            return
        self.view.alert("Lâmpadas", search_summary(self.cfg["lights"], report))
        self.restart_video()  # pega IPs novos

    # ---------- ajustes ----------
    def set_speed(self, key):
        self._set("profile", key)
        if self.runner:
            self.runner.set_speed(key)

    def set_brightness_mode(self, key):
        self._set("brightness_mode", key)

    def set_source(self, key, on):
        self._set("sources", {**self.cfg["sources"], key: bool(on)})

    def set_dark_off(self, on):
        self._set("dark_off", bool(on))


def search_summary(lights: dict, report: dict) -> str:
    on = [l["name"] for k, l in lights.items() if k in report["online"]]
    off = [l["name"] for k, l in lights.items() if k not in report["online"]]
    msg = []
    if on:
        msg.append("Na rede: " + ", ".join(on))
    if off:
        msg.append("Não responderam (desligadas no interruptor?): " + ", ".join(off))
    if report.get("new"):
        msg.append("Novas: " + ", ".join(report["new"]))
    if report.get("no_key"):
        msg.append(f"{plural(len(report['no_key']), 'aparelho Tuya', 'aparelhos Tuya')} sem chave. "
                   "Se for lâmpada, adicione no Smart Life com a mesma conta e procure de novo.")
    if report.get("cloud_error"):
        msg.append("Não consegui falar com a nuvem Tuya (usei as chaves já salvas). Se isso continuar, "
                   f"entre de novo em Conta Tuya…\n\nDetalhe: {report['cloud_error']}")
    return "\n\n".join(msg) or "Nenhuma lâmpada encontrada."
