"""AmbiLuz — ícone na barra de menus que deixa as lâmpadas da cor do vídeo na tela.

O menu mostra um cartão por lâmpada (nome, cômodo, cor atual). Clicando num cartão, os
controles de baixo passam a valer para aquela lâmpada: seguir o vídeo, seguir o Spotify
ou ter uma luz fixa (cor ou branco), brilho, posição no vídeo etc."""
import colorsys
import plistlib
import queue
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

import rumps

from ambiluz import cloud_key, cloud_qr, config, discovery
from ambiluz.capture import SOURCE_NAMES
from ambiluz.engine import led_hue, screen_hue
from ambiluz.manual import ManualControl
from ambiluz.menuviews import (BrightnessSlider, ColorWheel, ColourTabs, LightCards, MenuDelegate, QrPanel, Swatch,
                               SwitchRow, WhiteList, section_header)
from ambiluz.music import MusicRunner
from ambiluz.runner import AmbiRunner, identify_offline

IDLE = "💡"
WAITING = "💤"  # ligado, esperando um vídeo
MUSIC = "🎵"

SPEEDS = {"rapida": "Rápida (pisca junto com explosões)", "cinema": "Suave (transições lentas)"}
BRIGHTNESS = {"adaptive": "Imersivo (se adapta como o olho)",
              "screen": "Segue o brilho da tela",
              "fixed": "Fixo (só a cor muda)"}

# nomes das cores no cartão: (nome, matiz na tela, saturação)
COLOURS = [("Vermelho", 0, 1.0), ("Laranja", 22, 1.0), ("Âmbar", 38, 1.0), ("Amarelo", 54, 1.0),
           ("Lima", 85, 1.0), ("Verde", 125, 1.0), ("Menta", 155, 0.8), ("Ciano", 185, 1.0),
           ("Azul-céu", 205, 0.85), ("Azul", 228, 1.0), ("Índigo", 250, 1.0), ("Roxo", 272, 1.0),
           ("Violeta", 290, 0.85), ("Magenta", 310, 1.0), ("Rosa", 332, 0.8), ("Rosa-claro", 345, 0.45)]
# (nome, kelvin, cor da bolinha)
WHITES = [("Branco quente", 2700, (1.0, 0.78, 0.54)), ("Branco suave", 3300, (1.0, 0.85, 0.68)),
          ("Branco neutro", 4000, (1.0, 0.92, 0.82)), ("Luz do dia", 5000, (1.0, 0.97, 0.94)),
          ("Branco frio", 6500, (0.88, 0.93, 1.0))]
READ_EVERY = 15  # s mínimos entre leituras do estado das lâmpadas ao abrir o menu
IDLE_STATUS = "Nenhuma lâmpada no vídeo ou no Spotify"
# o que o Spotify está fazendo, para o cartão e para a primeira linha do menu
SPOTIFY_CARD = {"paused": "♪ Spotify pausado", "stopped": "♪ Spotify parado", "closed": "♪ Spotify fechado",
                "denied": "♪ Sem permissão no Spotify"}
SPOTIFY_STATUS = {"paused": "Spotify pausado", "stopped": "Spotify parado",
                  "closed": "Abra o Spotify e dê play",
                  "denied": "Libere o AmbiLuz em Ajustes do Sistema → Privacidade → Automação → Spotify"}

TUYA_SITE = "https://platform.tuya.com"
PRIVACY = {"audio": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
           "automation": "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"}
TUYA_HELP = ("Lâmpadas Tuya (Elgin Smart, Smart Life…) só aceitam comandos com uma chave que fica "
             "na nuvem da Tuya. Para o AmbiLuz buscar as chaves:\n\n"
             "1. Coloque as lâmpadas no app Smart Life.\n"
             "2. No Smart Life, abra Eu → engrenagem → Conta e Segurança e copie o Código do Usuário.\n"
             "3. Digite o código abaixo e escaneie com o Smart Life o QR code que vai aparecer.")
TUYA_KEYS_HELP = ("Use só se o login por QR code não funcionar. Precisa de uma conta de desenvolvedor:\n\n"
                  "1. No site da Tuya: Cloud → Development → Create Cloud Project "
                  "(Smart Home, data center Western America).\n"
                  "2. No projeto: Devices → Link App Account, e escaneie o QR code pelo Smart Life.\n"
                  "3. Copie o Access ID da aba Overview e cole abaixo.")


def _bundle():
    if not getattr(sys, "frozen", False):
        return None
    from Foundation import NSBundle
    p = Path(NSBundle.mainBundle().bundlePath())
    return p if p.suffix == ".app" else None


BUNDLE = _bundle()
LOGIN_AGENT = Path.home() / "Library/LaunchAgents/local.ambiluz.app.plist"


def hue_emoji(h, s, v):
    if v < 0.06:
        return "⚫"
    if s < 0.2:
        return "⚪"
    for limit, e in [(15, "🔴"), (45, "🟠"), (70, "🟡"), (165, "🟢"), (255, "🔵"), (320, "🟣"), (361, "🔴")]:
        if h < limit:
            return e
    return "⚪"


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def short(text, n=28):
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def kelvin_rgb(k):
    pts = [(kk, rgb) for _, kk, rgb in WHITES]
    if k <= pts[0][0]:
        return pts[0][1]
    for (k0, c0), (k1, c1) in zip(pts, pts[1:]):
        if k <= k1:
            t = (k - k0) / (k1 - k0)
            return tuple(a + (b - a) * t for a, b in zip(c0, c1))
    return pts[-1][1]


def white_name(k):
    return min(WHITES, key=lambda w: abs(w[1] - k))[0]


def colour_name(h, s):
    """Nome da cor da paleta mais parecida, ou "Cor personalizada"."""
    if s < 0.15:
        return "Branco (cor)"
    best = min(COLOURS, key=lambda c: abs((c[1] - h + 180) % 360 - 180) + 60 * abs(c[2] - s))
    close = abs((best[1] - h + 180) % 360 - 180) < 10 and abs(best[2] - s) < 0.2
    return best[0] if close else "Cor personalizada"


class AmbiLuzApp(rumps.App):
    def __init__(self):
        super().__init__("AmbiLuz", title=IDLE, quit_button=None)
        self.cfg = config.load()
        self.runner = None
        self.failed = None
        self.ui = queue.Queue()      # trabalho de threads que precisa rodar na thread do menu
        self.online = None           # ids que responderam na última busca (None = ainda não buscou)
        self.searching = False
        self.qr = None               # janela do QR code, enquanto espera a leitura
        self.qr_cancel = threading.Event()
        self.live = {}               # id -> último estado conhecido {on, mode, h (LED), s, v, kelvin, error}
        self.last_read = 0.0
        self.manual = ManualControl(
            runner=lambda: self.runner,
            follows=lambda lid: bool(self.cfg["lights"].get(lid, {}).get("enabled")),
            on_result=lambda lid, e: self._later(lambda: self._manual_result(lid, e)),
            on_state=lambda lid, st, act: self._later(lambda: self._manual_state(lid, st, act)),
            on_learned=lambda lid, ip, v: self._later(lambda: self._learned(lid, ip, v)))
        self.music = MusicRunner(on_error=lambda problem: self._later(lambda: self._music_problem(problem)))

        self.status_item = rumps.MenuItem(IDLE_STATUS)
        self._build_light_controls()
        self.all_item = rumps.MenuItem("Apagar todas", callback=self.toggle_all)
        self._build_settings()

        self.menu = [self.status_item, None,
                     self.cards_item, None,
                     *self.light_items, None,
                     self.all_item, self.settings_menu, rumps.MenuItem("Sair", callback=self.quit_app)]
        self.menu_delegate = MenuDelegate.make(self._menu_opened)
        self._menu._menu.setDelegate_(self.menu_delegate)
        self._sync_checks()
        self._select(self.cfg.get("selected"))

        timer = rumps.Timer(self.refresh, 0.4)
        timer.start()
        # também com o menu aberto, para os cartões mostrarem a cor ao vivo
        from AppKit import NSEventTrackingRunLoopMode
        from Foundation import NSRunLoop
        NSRunLoop.currentRunLoop().addTimer_forMode_(timer._nstimer, NSEventTrackingRunLoopMode)

        # atualiza IPs, cômodos e quem está ligado; na primeira vez, oferece configurar
        need_cloud = not config.load_cloud_devices() or any(
            l.get("type") == "tuya" and "room" not in l for l in self.cfg["lights"].values())
        self._search(silent=True, use_cloud=need_cloud)
        # volta a fazer o que cada lâmpada fazia: seguir o vídeo ou o Spotify
        self._once(1, self._start_video)
        self._once(1, lambda: [self._music_add(lid) for lid, l in self._controllable().items()
                               if l.get("music") and not l.get("enabled")])

    # ---------- utilidades ----------
    def _once(self, delay, fn):
        def run(timer):
            timer.stop()
            fn()
        rumps.Timer(run, delay).start()

    def _later(self, fn):
        """Agenda fn na thread do menu (chamado de outras threads)."""
        self.ui.put(fn)

    def _set(self, key, value):
        self.cfg[key] = value
        config.update(**{key: value})
        if self.runner:
            self.runner.cfg[key] = value

    def _controllable(self):
        """Lâmpadas que dá para comandar (Tuya precisa da chave)."""
        return {k: v for k, v in self.cfg["lights"].items() if v.get("type") == "wiz" or v.get("key")}

    def _light(self, lid=None):
        return self.cfg["lights"].get(lid or self.selected)

    def _mode(self, lid=None):
        """O que a lâmpada está fazendo: "video", "music" ou "fixed" (luz fixa)."""
        l = self._light(lid)
        return "video" if l.get("enabled") else "music" if l.get("music") else "fixed"

    def _sync_checks(self):
        for key, label in SPEEDS.items():
            self.speed_menu[label].state = self.cfg["profile"] == key
        for key, label in BRIGHTNESS.items():
            self.bright_menu[label].state = self.cfg["brightness_mode"] == key
        for key, label in SOURCE_NAMES.items():
            self.sources_menu[label].state = bool(self.cfg["sources"].get(key))
        self.dark_item.state = bool(self.cfg.get("dark_off"))
        self.login_item.state = LOGIN_AGENT.exists()

    # ---------- montagem do menu ----------
    @staticmethod
    def _view_item(key, view):
        item = rumps.MenuItem(key, callback=lambda _: None)  # com callback o item fica habilitado
        item._menuitem.setView_(view)
        return item

    def _build_light_controls(self):
        self.cards = LightCards.make(self._select_card, self._power_card)
        self.cards_item = self._view_item("·cartões", self.cards)
        self.light_header = rumps.MenuItem("·lâmpada")
        self.light_header._menuitem = section_header("Lâmpada")
        self.follow = SwitchRow.make("play.tv", "Seguir o vídeo", self.set_follow)
        self.music_switch = SwitchRow.make("music.note", "Seguir o Spotify", self.set_music)
        self.wheel = ColorWheel.make(self.pick_colour, self._hover_colour)
        self.whites = WhiteList.make([Swatch(n, rgb, k, f"{k} K") for n, k, rgb in WHITES], self.pick_white,
                                     self._hover)
        self.tabs = ColourTabs.make(self.wheel, self.whites)
        self.level = BrightnessSlider.make(0.8, self.pick_level)
        self.more_menu = rumps.MenuItem("Mais")
        self.position_menu = rumps.MenuItem("Posição no vídeo")
        for pos, label in config.POSITIONS.items():
            self.position_menu.add(rumps.MenuItem(label, callback=partial(self.pick_position, pos)))
        self.more_menu.add(self.position_menu)
        self.more_menu.add(rumps.MenuItem("Piscar para identificar", callback=self.identify))
        self.more_menu.add(rumps.separator)
        self.more_menu.add(rumps.MenuItem("Renomear…", callback=self.rename))
        self.more_menu.add(rumps.MenuItem("Mudar cômodo…", callback=self.change_room))
        self.light_items = [self.light_header, self._view_item("·seguir", self.follow),
                            self._view_item("·música", self.music_switch), self._view_item("·cor", self.tabs),
                            self._view_item("·brilho", self.level), self.more_menu]

    def _build_settings(self):
        self.settings_menu = rumps.MenuItem("Ajustes")
        self.speed_menu = rumps.MenuItem("Reação ao vídeo")
        for key, label in SPEEDS.items():
            self.speed_menu.add(rumps.MenuItem(label, callback=partial(self.pick_speed, key)))
        self.bright_menu = rumps.MenuItem("Brilho no vídeo")
        for key, label in BRIGHTNESS.items():
            self.bright_menu.add(rumps.MenuItem(label, callback=partial(self.pick_brightness, key)))
        self.sources_menu = rumps.MenuItem("Fontes de vídeo")
        for key, label in SOURCE_NAMES.items():
            self.sources_menu.add(rumps.MenuItem(label, callback=partial(self.toggle_source, key)))
        self.dark_item = rumps.MenuItem("Apagar em cenas escuras", callback=self.toggle_dark)
        self.search_item = rumps.MenuItem("Procurar lâmpadas na rede", callback=lambda _: self._search(silent=False))
        self.login_item = rumps.MenuItem("Abrir ao iniciar o Mac",
                                         callback=self.toggle_login if BUNDLE else None)
        for it in (self.speed_menu, self.bright_menu, self.sources_menu, self.dark_item, None,
                   self.search_item, rumps.MenuItem("Conta Tuya (chaves das lâmpadas)…", callback=self.tuya_account),
                   None, self.login_item):
            self.settings_menu.add(rumps.separator if it is None else it)

    # ---------- cartões ----------
    def _select_card(self, lid):
        self._select(lid)
        self.cards.set_cards(self._cards())

    def _select(self, lid):
        lights = self._controllable()
        if lid not in lights:
            lid = next(iter(lights), None)
        changed = lid != getattr(self, "selected", "·")
        self.selected = lid
        if self.cfg.get("selected") != lid:
            self._set("selected", lid)
        for item in self.light_items:
            item._menuitem.setHidden_(lid is None)
        if lid:
            if changed:  # abre na aba do que a lâmpada está fazendo
                m, live = self._light()["manual"], self.live.get(lid, {})
                self.tabs.set_tab(live["mode"] if live.get("mode") in ("colour", "white") else m["mode"])
            self._sync_controls()
        self.cards.set_cards(self._cards())

    def _header_title(self):
        l = self._light()
        return f"{l.get('name') or self.selected}" + (f" · {l['room']}" if l.get("room") else "")

    def _sync_controls(self):
        """Mostra nos controles o estado da lâmpada escolhida."""
        l = self._light()
        self.light_header._menuitem.setTitle_(self._header_title())
        mode, m = self._mode(), l["manual"]
        self.follow.set_on(mode == "video")
        self.music_switch.set_on(mode == "music")
        if mode == "video":
            same = False
            self.level.set_value(float(l.get("video_cap", 1.0)))
        elif mode == "music":  # a luz com o Spotify parado; tocando, o brilho é o das batidas
            same = True
            self.level.set_value(m["v"])
        else:
            live = self.live.get(self.selected, {})
            same = not live.get("mode") or live.get("mode") == m["mode"]
            if same and m["mode"] == "colour" and live.get("h") is not None:
                same = abs((screen_hue(live["h"]) - m["h"] + 180) % 360 - 180) < 4
            if same and m["mode"] == "white" and live.get("kelvin"):
                same = abs(live["kelvin"] - m["kelvin"]) < 150
            self.level.set_value(live.get("v", m["v"]) if same else m["v"])
        self.wheel.set_mark((m["h"], m["s"]) if same and m["mode"] == "colour" else None)
        self.whites.select_value(lambda k: same and m["mode"] == "white" and k == m["kelvin"])
        for pos, label in config.POSITIONS.items():
            self.position_menu[label].state = l.get("position", "full") == pos

    def _cards(self):
        cards = []
        r = self.runner
        for lid, l in self._controllable().items():
            live = self.live.get(lid, {})
            on = live.get("on", True)
            rgb, status = None, None
            follows = bool(l.get("enabled"))
            music = l.get("music") and not follows
            if music:
                m, mr = l["manual"], self.music
                on = True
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
            elif follows and r:
                c = r.light_colour(lid)
                if c:
                    h, s, v, on = c
                    rgb = colorsys.hsv_to_rgb(screen_hue(h) / 360, s, 1.0)
                    status = f"▶ {r.watching}"
                elif not r.running:
                    status = "Conectando…"
                else:
                    active, managed = r.light(lid)
                    status = "Esperando vídeo" if active else "Sem resposta"
            elif follows:
                status = "Segue o vídeo · sem resposta"
            if rgb is None:
                mode = live.get("mode")
                if mode == "colour":
                    h = screen_hue(live.get("h", 0))
                    rgb = colorsys.hsv_to_rgb(h / 360, live.get("s", 1), 1.0)
                    desc = colour_name(h, live.get("s", 1))
                elif mode == "white":
                    rgb = kelvin_rgb(live.get("kelvin", 2700))
                    desc = white_name(live.get("kelvin", 2700))
                elif mode == "scene":
                    rgb, desc = (1.0, 0.85, 0.6), "Cena do app"
                else:
                    rgb, desc = (1.0, 0.85, 0.6), "Ligada"
                if status is None:
                    if not on:
                        status = "Desligada"
                    elif "v" in live and mode in ("colour", "white"):
                        status = f"{desc} · {max(1, round(live['v'] * 100))}%"
                    else:
                        status = desc
            if live.get("error") and not music and not (follows and r and r.running):
                status = "Sem resposta"
            cards.append({"id": lid, "name": l.get("name") or lid, "room": l.get("room", ""),
                          "status": status, "on": bool(on), "rgb": tuple(round(x, 3) for x in rgb),
                          "selected": lid == self.selected})
        return cards

    def _power_card(self, lid):
        self._select(lid)
        on = not self.live.get(lid, {}).get("on", True)
        if not on:  # apagar uma lâmpada do vídeo ou da música: ela sai de lá
            self._detach(lid)
        self._send(lid, ("power", on))

    def _hover(self, name):
        self.light_header._menuitem.setTitle_(f"{self._header_title()}  →  {name}" if name else self._header_title())

    def _hover_colour(self, hs):
        self._hover(hs and colour_name(*hs))

    def _readable(self, lights=None):
        """Lâmpadas cujo estado dá para ler (a música está com a conexão das dela)."""
        return {k: v for k, v in (lights or self._controllable()).items() if self._mode(k) != "music"}

    def _menu_opened(self):
        if time.monotonic() - self.last_read > READ_EVERY:
            self.last_read = time.monotonic()
            self.manual.read_state(self._readable())

    # ---------- controles da lâmpada escolhida ----------
    def _send(self, lid, action):
        """Manda um comando para a lâmpada e já mostra no cartão."""
        if action[0] != "power":
            self._detach(lid)
        self.manual.send(lid, self._light(lid), action)
        self._manual_state(lid, None, action)

    def _detach(self, lid):
        """Tira a lâmpada do vídeo e da música, sem mudar a luz dela."""
        mode = self._mode(lid)
        if mode == "video":
            self._unfollow(lid, apply=False)
        elif mode == "music":
            self._music_off(lid)

    def _apply_fixed(self, lid):
        m = self._light(lid)["manual"]
        if m["mode"] == "colour":
            self._send(lid, ("colour", led_hue(m["h"]), m["s"], m["v"]))
        else:
            self._send(lid, ("white", m["v"], m["kelvin"]))

    def _set_fixed(self, **values):
        """Muda a luz escolhida da lâmpada. Na música, ela continua pulsando com a nova luz."""
        lid = self.selected
        self.cfg = config.update_light(lid, manual={**self._light(lid)["manual"], **values})
        if self._mode(lid) == "music":
            self.music.set_base(lid, self._music_base(lid))
        else:
            self._apply_fixed(lid)
        self._sync_controls()

    def pick_colour(self, h, s):
        self._set_fixed(mode="colour", h=float(h), s=float(s))

    def pick_white(self, kelvin):
        self._set_fixed(mode="white", kelvin=int(kelvin))

    def pick_level(self, v):
        v = max(0.01, min(1.0, v))
        if self._mode() == "video":  # o controle é o brilho desta lâmpada no vídeo
            self.cfg = config.update_light(self.selected, video_cap=v)
            if self.runner:
                self.runner.set_light_value(self.selected, "video_cap", v)
        else:  # luz fixa; na música, o brilho das batidas
            self._set_fixed(v=v)

    def set_follow(self, on):
        lid = self.selected
        if on:
            if self._mode(lid) == "music":
                self._music_off(lid)
            self.cfg = config.update_light(lid, enabled=True)
            if self.runner:
                info = self._light(lid)
                r = self.runner

                def add():
                    self.manual.wait_hold()      # a música largar a lâmpada
                    self.manual.release(lid)     # a sincronização abre a conexão dela
                    r.add_light(lid, info)
                threading.Thread(target=add, daemon=True).start()
            else:
                self._start_video()
        else:
            self._unfollow(lid, apply=True)
        self._sync_controls()
        self.cards.set_cards(self._cards())

    def _unfollow(self, lid, apply):
        self.cfg = config.update_light(lid, enabled=False)
        if self.runner and not config.is_configured(self.cfg):
            self._stop_runner()  # ninguém mais segue o vídeo
        if apply:
            self._apply_fixed(lid)
        if lid == self.selected:
            self.follow.set_on(False)

    # ---------- música ----------
    def _music_base(self, lid):
        m = self._light(lid)["manual"]
        return {"mode": m["mode"], "h": led_hue(m["h"]), "s": m["s"], "kelvin": m["kelvin"], "v": m["v"]}

    def set_music(self, on):
        lid = self.selected
        if on:
            if self._mode(lid) == "video":
                self._unfollow(lid, apply=False)
            self.cfg = config.update_light(lid, music=True)
            self._music_add(lid)
        else:
            self._music_off(lid)
        self._sync_controls()
        self.cards.set_cards(self._cards())

    def _music_add(self, lid):
        info, base, r = self._light(lid), self._music_base(lid), self.runner
        live = self.live.setdefault(lid, {})
        live["on"] = True
        live.pop("error", None)

        def work():
            self.manual.wait_hold()  # o vídeo terminar de largar a lâmpada
            if r:
                b = r.remove_light(lid)
                if b is not None:
                    b.close()
            self.manual.release(lid)
            self.music.add(lid, info, base)
        threading.Thread(target=work, daemon=True).start()

    def _music_off(self, lid):
        """Para de pulsar; a lâmpada fica com a luz escolhida."""
        self.cfg = config.update_light(lid, music=False)
        b = self._music_base(lid)
        done = threading.Event()
        self.manual.hold_until(done)  # comandos manuais esperam a música largar a lâmpada

        def work():
            try:
                self.music.remove(lid)
            finally:
                done.set()
        threading.Thread(target=work, daemon=True).start()
        self._manual_state(lid, None, ("colour", b["h"], b["s"], b["v"]) if b["mode"] == "colour"
                           else ("white", b["v"], b["kelvin"]))
        if lid == self.selected:
            self.music_switch.set_on(False)

    def _music_problem(self, problem):
        """Avisa (uma vez) da permissão que falta; as lâmpadas continuam no Spotify."""
        if problem == "audio":
            text = ("As lâmpadas estão nas cores da música, mas não pulsam: o AmbiLuz não tem permissão "
                    "para ouvir o som do Spotify.\n\nLibere em Ajustes do Sistema → Privacidade e Segurança → "
                    "Gravação de Tela e Áudio do Sistema. Se já está liberado, feche e abra o AmbiLuz: o macOS "
                    "só aplica a permissão depois disso.")
        else:
            text = ("Para as lâmpadas seguirem o Spotify, deixe o AmbiLuz controlar o Spotify em Ajustes do "
                    "Sistema → Privacidade e Segurança → Automação.")
        if rumps.alert("AmbiLuz", text, ok="Abrir Ajustes", cancel="Depois"):
            subprocess.Popen(["/usr/bin/open", PRIVACY[problem]])

    def pick_position(self, pos, _):
        self.cfg = config.update_light(self.selected, position=pos)
        if self.runner:
            self.runner.set_position(self.selected, pos)
        self._sync_controls()

    def identify(self, _):
        lid = self.selected
        if self.runner and self.runner.identify(lid) or self.music.identify(lid):
            return
        info = self._light(lid)

        def work():
            try:
                self.manual.release(lid)  # a Tuya não gosta de duas conexões ao mesmo tempo
                identify_offline(lid, info)
            except Exception as e:
                msg = str(e)
                self._later(lambda: rumps.alert("AmbiLuz", f"Não consegui piscar {info.get('name')}.\n\n{msg}"))
        threading.Thread(target=work, daemon=True).start()

    def _ask(self, title, message, default):
        r = rumps.Window(message=message, title=title, default_text=default or "", ok="Salvar",
                         cancel="Cancelar", dimensions=(260, 24)).run()
        return r.text.strip() if r.clicked == 1 else None

    def rename(self, _):
        l = self._light()
        name = self._ask("Renomear lâmpada", f"Novo nome para “{l.get('name')}”:", l.get("name"))
        if name:
            self.cfg = config.update_light(self.selected, name=name, name_user=True)
            self._select(self.selected)

    def change_room(self, _):
        l = self._light()
        room = self._ask("Cômodo", f"Em que cômodo fica “{l.get('name')}”?", l.get("room"))
        if room is not None:
            self.cfg = config.update_light(self.selected, room=room, room_user=True)
            self._select(self.selected)

    def toggle_all(self, _):
        lights = self._controllable()
        on = not any(self.live.get(lid, {}).get("on", True) for lid in lights)
        for lid in lights:
            if not on:
                self._detach(lid)
            self.manual.send(lid, self._light(lid), ("power", on))
            self._manual_state(lid, None, ("power", on))
        if self.selected:
            self._sync_controls()

    # ---------- respostas das lâmpadas ----------
    def _manual_result(self, lid, error):
        live = self.live.setdefault(lid, {})
        if error:
            print(f"[AmbiLuz] {self._light(lid).get('name', lid)}: {error}", flush=True)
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
        if lid == self.selected and state:
            self._sync_controls()
        self.all_item.title = ("Apagar todas" if any(self.live.get(k, {}).get("on", True)
                                                     for k in self._controllable()) else "Acender todas")

    def _learned(self, lid, ip, version):
        self.cfg = config.update_light(lid, ip=ip, version=version)

    # ---------- busca de lâmpadas ----------
    def _search(self, silent, use_cloud=True):
        if self.searching:
            return
        self.searching = True
        self.search_item.title = "Procurando na rede…"

        def work():
            try:
                report = discovery.discover(use_cloud=use_cloud)
            except Exception as e:
                report = {"error": str(e)}
            self._later(lambda: self._search_done(report, silent))
        threading.Thread(target=work, daemon=True).start()

    def _search_done(self, report, silent):
        self.searching = False
        self.search_item.title = "Procurar lâmpadas na rede"
        self.cfg = config.load()
        if "error" not in report:
            self.online = report["online"]
            for lid in self.cfg["lights"]:
                if lid not in self.online:
                    self.live.setdefault(lid, {})["error"] = "não respondeu na busca"
        self._select(self.selected)
        self.last_read = time.monotonic()
        self.manual.read_state({k: v for k, v in self._readable().items() if k in (self.online or ())})
        if silent:
            if not self.cfg["lights"] and not discovery.has_account():
                if rumps.alert("Bem-vindo ao AmbiLuz",
                               "Não achei nenhuma lâmpada que eu já saiba controlar.\n\n"
                               "Para lâmpadas Tuya (Elgin Smart, Smart Life…), o AmbiLuz precisa entrar na sua "
                               "conta do Smart Life com um QR code. Configurar agora?",
                               ok="Configurar", cancel="Depois"):
                    self.tuya_account(None)
            return
        if "error" in report:
            rumps.alert("AmbiLuz", f"A busca falhou: {report['error']}")
            return
        on = [l["name"] for k, l in self.cfg["lights"].items() if k in report["online"]]
        off = [l["name"] for k, l in self.cfg["lights"].items() if k not in report["online"]]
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
            msg.append("Não consegui falar com a nuvem Tuya (usei as chaves já salvas). "
                       "Se isso continuar, entre de novo em Ajustes → Conta Tuya…\n\n"
                       f"Detalhe: {report['cloud_error']}")
        rumps.alert("Lâmpadas", "\n\n".join(msg) or "Nenhuma lâmpada encontrada.")
        if self.runner:  # pega IPs novos
            self._restart()

    def tuya_account(self, _):
        """Login por QR code: pede o Código do Usuário e mostra o QR até o Smart Life ler."""
        if self.qr:
            self.qr.show()
            return
        w = rumps.Window(message=TUYA_HELP, title="Conta Tuya: Código do Usuário",
                         default_text=(config.load_session() or {}).get("user_code", ""),
                         ok="Continuar", cancel="Cancelar", dimensions=(360, 24))
        w.add_button("Usar Access ID e Secret (avançado)…")
        r = w.run()
        if r.clicked == 2:
            self.tuya_access_id()
            return
        code = r.text.strip()
        if r.clicked != 1 or not code:
            return
        cancel = self.qr_cancel = threading.Event()
        panel = self.qr = QrPanel.make(on_cancel=lambda: self._qr_closed(cancel))

        def show(text, seconds):
            png = cloud_qr.qr_png(text)
            self._later(lambda: panel.set_qr(png, seconds))

        def work():
            try:
                session = cloud_qr.login(code, show, cancel)
            except cloud_qr.LoginCancelled:
                return  # a janela já foi fechada
            except Exception as e:
                msg = str(e)
                self._later(lambda: [self._qr_done(panel), rumps.alert("Conta Tuya", msg)])
                return
            self._later(lambda: [self._qr_done(panel), self._link(lambda: cloud_qr.link_account(session))])
        threading.Thread(target=work, daemon=True).start()

    def _qr_closed(self, cancel):
        cancel.set()
        self.qr = None

    def _qr_done(self, panel):
        panel.close()
        if self.qr is panel:
            self.qr = None

    def tuya_access_id(self):
        """O método antigo, com um projeto em platform.tuya.com."""
        creds = config.load_cloud() or {}
        while True:
            w = rumps.Window(message=TUYA_KEYS_HELP, title="Conta Tuya: Access ID",
                             default_text=creds.get("apiKey", ""),
                             ok="Continuar", cancel="Cancelar", dimensions=(360, 24))
            w.add_button("Abrir site da Tuya")
            r = w.run()
            if r.clicked == 2:
                subprocess.Popen(["/usr/bin/open", TUYA_SITE])
                continue
            break
        access_id = r.text.strip()
        if r.clicked != 1 or not access_id:
            return
        r = rumps.Window(message="Agora cole o Access Secret (Client Secret), da mesma aba Overview.",
                         title="Conta Tuya: Access Secret", ok="Buscar lâmpadas", cancel="Cancelar",
                         dimensions=(360, 24), secure=True).run()
        secret = r.text.strip()
        if r.clicked != 1 or not secret:
            return
        self._link(lambda: cloud_key.link_account(access_id, secret),
                   hint="\n\nConfira o data center do projeto, se a conta Smart Life foi vinculada e se as "
                        "lâmpadas aparecem na aba Devices.")

    def _link(self, link, hint=""):
        """Roda link() (baixa as chaves e procura as lâmpadas) fora da thread do menu."""
        self.searching = True
        self.search_item.title = "Procurando na rede…"

        def work():
            try:
                report = link()
                self._later(lambda: self._search_done(report, silent=False))
            except Exception as e:
                msg = str(e)

                def fail():
                    self.searching = False
                    self.search_item.title = "Procurar lâmpadas na rede"
                    rumps.alert("Conta Tuya", msg + hint)
                self._later(fail)
        threading.Thread(target=work, daemon=True).start()

    # ---------- sincronização com o vídeo ----------
    def _start_video(self):
        """Liga a sincronização se alguma lâmpada segue o vídeo (ela fica esperando um vídeo)."""
        if self.runner:
            return
        self.cfg = config.load()
        if not config.is_configured(self.cfg):
            return
        self.title = "⏳"
        self.runner = AmbiRunner(self.cfg)
        threading.Thread(target=self._start, args=(self.runner,), daemon=True).start()

    def _save_learned(self, runner):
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
        threading.Thread(target=stop, daemon=True).start()

    def _restart(self):
        self._stop_runner()
        self._once(2.5, self._start_video)

    def _start(self, runner):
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

    def _status(self):
        """(ícone da barra de menus, primeira linha do menu)."""
        r, m = self.runner, self.music
        if r and r.running and r.watching:
            if r.errors:
                return "⚠️", "Uma lâmpada não responde, tentando de novo…"
            if r.drm_warning:
                return "⚠️", f"{r.watching}: tela preta (vídeo protegido contra captura)"
            if r.dark:
                return "🌑", f"{r.watching}: cena escura, lâmpadas apagadas"
            on, off = r.names()
            count = plural(len(on), "lâmpada", "lâmpadas") + (f", {len(off)} sem resposta" if off else "")
            return hue_emoji(*r.current), f"Sincronizando com {r.watching} · {count}"
        if m.active and m.state == "playing":
            t = m.track
            song = f"♪ {short(t.name)} — {short(t.artist)}" if t else "♪ Spotify"
            return MUSIC, song + {"canvas": " · cores do Canvas", "capa": " · cores da capa"}.get(m.source, "")
        if r and not r.running:
            return "⏳", "Conectando às lâmpadas…"
        if r:
            if r.errors:
                return "⚠️", "Uma lâmpada não responde, tentando de novo…"
            on, off = r.names()
            count = plural(len(on), "lâmpada", "lâmpadas") + (f", {len(off)} sem resposta" if off else "")
            return WAITING, f"Esperando um vídeo · {count}"
        if m.active:
            return IDLE, SPOTIFY_STATUS.get(m.state, "Esperando o Spotify")
        return IDLE, IDLE_STATUS

    def refresh(self, _):
        while not self.ui.empty():
            try:
                self.ui.get_nowait()()
            except Exception as e:
                print(f"[AmbiLuz] erro no menu: {e!r}", flush=True)
        self.cards.set_cards(self._cards())
        if self.qr:
            self.qr.tick()
        if self.failed:
            err, self.failed = self.failed, None
            self.runner = None
            self.title = IDLE
            rumps.alert("AmbiLuz", "Não consegui falar com nenhuma lâmpada que segue o vídeo.\n\n"
                        "Elas estão ligadas no interruptor e no mesmo Wi-Fi do Mac? Para tentar de novo, "
                        "desligue e ligue Seguir o vídeo.\n\n"
                        f"Detalhe: {err}")
            return
        title, status = self._status()
        if self.title != title:
            self.title = title
        if self.status_item.title != status:
            self.status_item.title = status

    # ---------- ajustes ----------
    def pick_speed(self, key, _):
        self._set("profile", key)
        if self.runner:
            self.runner.set_speed(key)
        self._sync_checks()

    def pick_brightness(self, key, _):
        self._set("brightness_mode", key)
        self._sync_checks()

    def toggle_source(self, key, _):
        sources = dict(self.cfg["sources"])
        sources[key] = not sources.get(key)
        self._set("sources", sources)
        self._sync_checks()

    def toggle_dark(self, _):
        self._set("dark_off", not self.cfg.get("dark_off"))
        self._sync_checks()

    def toggle_login(self, _):
        if LOGIN_AGENT.exists():
            LOGIN_AGENT.unlink()
        else:
            LOGIN_AGENT.parent.mkdir(parents=True, exist_ok=True)
            with open(LOGIN_AGENT, "wb") as f:
                plistlib.dump({"Label": "local.ambiluz.app",
                               "ProgramArguments": ["/usr/bin/open", "-a", str(BUNDLE)],
                               "RunAtLoad": True}, f)
        self._sync_checks()

    def quit_app(self, _):
        self.qr_cancel.set()
        if self.runner:
            self.runner.stop()
            self._save_learned(self.runner)
        self.music.stop()
        rumps.quit_application()


def _setup_log():
    """No app instalado, erros vão para ~/Library/Logs/AmbiLuz.log (até 1 MB, depois roda)."""
    if not BUNDLE:
        return
    log = config.LOG_PATH
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 1_000_000:
            log.replace(log.with_suffix(".log.1"))
        sys.stdout = sys.stderr = open(log, "a", buffering=1, encoding="utf-8")
    except OSError:
        pass


def main():
    _setup_log()
    from AppKit import NSApplication
    # só barra de menus: sem ícone no Dock (1 = NSApplicationActivationPolicyAccessory)
    NSApplication.sharedApplication().setActivationPolicy_(1)
    AmbiLuzApp().run()


if __name__ == "__main__":
    main()
