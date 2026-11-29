"""AmbiLuz — ícone na barra de menus que deixa as lâmpadas da cor do vídeo na tela.

O menu mostra um cartão por lâmpada (nome, cômodo, cor atual). Clicando num cartão, os
controles de baixo passam a valer para aquela lâmpada: seguir o vídeo ou ter uma luz
fixa (cor ou branco), brilho, posição no vídeo etc."""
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

from ambiluz import cloud_key, config, discovery
from ambiluz.capture import SOURCE_NAMES
from ambiluz.engine import led_hue, screen_hue
from ambiluz.manual import ManualControl
from ambiluz.menuviews import (BrightnessSlider, ColorPanelTarget, LightCards, MenuDelegate, Swatch, SwatchGrid,
                               SwitchRow, open_color_panel, section_header)
from ambiluz.runner import AmbiRunner, identify_offline

IDLE = "💡"
WAITING = "💤"  # ligado, esperando um vídeo

SPEEDS = {"rapida": "Rápida (pisca junto com explosões)", "cinema": "Suave (transições lentas)"}
BRIGHTNESS = {"adaptive": "Imersivo (se adapta como o olho)",
              "screen": "Segue o brilho da tela",
              "fixed": "Fixo (só a cor muda)"}
CAPS = [1.0, 0.8, 0.6, 0.4, 0.25]

# paleta: (nome, matiz na tela, saturação)
COLOURS = [("Vermelho", 0, 1.0), ("Laranja", 22, 1.0), ("Âmbar", 38, 1.0), ("Amarelo", 54, 1.0),
           ("Lima", 85, 1.0), ("Verde", 125, 1.0), ("Menta", 155, 0.8), ("Ciano", 185, 1.0),
           ("Azul-céu", 205, 0.85), ("Azul", 228, 1.0), ("Índigo", 250, 1.0), ("Roxo", 272, 1.0),
           ("Violeta", 290, 0.85), ("Magenta", 310, 1.0), ("Rosa", 332, 0.8), ("Rosa-claro", 345, 0.45)]
# (nome, kelvin, cor da bolinha)
WHITES = [("Branco quente", 2700, (1.0, 0.78, 0.54)), ("Branco suave", 3300, (1.0, 0.85, 0.68)),
          ("Branco neutro", 4000, (1.0, 0.92, 0.82)), ("Luz do dia", 5000, (1.0, 0.97, 0.94)),
          ("Branco frio", 6500, (0.88, 0.93, 1.0))]
READ_EVERY = 15  # s mínimos entre leituras do estado das lâmpadas ao abrir o menu

TUYA_SITE = "https://platform.tuya.com"
TUYA_HELP = ("Lâmpadas Tuya (Elgin Smart, Smart Life…) só aceitam comandos com uma chave que fica "
             "na nuvem da Tuya. Para o AmbiLuz buscar as chaves:\n\n"
             "1. Coloque as lâmpadas no app Smart Life.\n"
             "2. No site da Tuya: Cloud → Development → Create Cloud Project "
             "(Smart Home, data center Western America).\n"
             "3. No projeto: Devices → Link App Account, e escaneie o QR code pelo Smart Life.\n"
             "4. Copie o Access ID da aba Overview e cole abaixo.")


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
        self.live = {}               # id -> último estado conhecido {on, mode, h (LED), s, v, kelvin, error}
        self.last_read = 0.0
        self.notice = None           # (texto, até quando) para a primeira linha do menu
        self.panel_lid = None        # lâmpada da roda de cores aberta
        self.manual = ManualControl(
            runner=lambda: self.runner,
            follows=lambda lid: bool(self.cfg["lights"].get(lid, {}).get("enabled")),
            on_result=lambda lid, e: self._later(lambda: self._manual_result(lid, e)),
            on_state=lambda lid, st, act: self._later(lambda: self._manual_state(lid, st, act)),
            on_learned=lambda lid, ip, v: self._later(lambda: self._learned(lid, ip, v)))

        self.status_item = rumps.MenuItem("Sincronização desligada")
        self._build_light_controls()
        self.toggle_item = rumps.MenuItem("Sincronizar com o vídeo", callback=self.toggle)
        self.all_item = rumps.MenuItem("Apagar todas", callback=self.toggle_all)
        self._build_settings()

        self.menu = [self.status_item, None,
                     self.cards_item, None,
                     self.light_header, self.follow_item, self.colour_item, self.white_item, self.level_item,
                     self.more_colours_item, self.more_menu, None,
                     self.toggle_item, self.all_item, self.settings_menu, rumps.MenuItem("Sair", callback=self.quit_app)]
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
        if self.cfg.get("autostart") and config.is_configured(self.cfg):
            self._once(1, lambda: self.runner or self.toggle(None))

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

    def _notify(self, text, secs=6):
        self.notice = (text, time.monotonic() + secs)
        self.status_item.title = text

    def _controllable(self):
        """Lâmpadas que dá para comandar (Tuya precisa da chave)."""
        return {k: v for k, v in self.cfg["lights"].items() if v.get("type") == "wiz" or v.get("key")}

    def _light(self, lid=None):
        return self.cfg["lights"].get(lid or self.selected)

    def _sync_checks(self):
        for key, label in SPEEDS.items():
            self.speed_menu[label].state = self.cfg["profile"] == key
        for key, label in BRIGHTNESS.items():
            self.bright_menu[label].state = self.cfg["brightness_mode"] == key
        for cap in CAPS:
            self.bright_menu[f"    {int(cap * 100)}%"].state = abs(self.cfg["max_brightness"] - cap) < 0.01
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
        self.follow_item = self._view_item("·seguir", self.follow)
        colours = [Swatch(n, colorsys.hsv_to_rgb(h / 360, s, 1.0), (h, s)) for n, h, s in COLOURS]
        whites = [Swatch(f"{n} · {k} K", rgb, k) for n, k, rgb in WHITES]
        self.colour_grid = SwatchGrid.make(colours, self.pick_colour, self._hover)
        self.white_grid = SwatchGrid.make(whites, self.pick_white, self._hover)
        self.level = BrightnessSlider.make(0.8, self.pick_level)
        self.colour_item = self._view_item("·cores", self.colour_grid)
        self.white_item = self._view_item("·brancos", self.white_grid)
        self.level_item = self._view_item("·brilho", self.level)
        self.more_colours_item = rumps.MenuItem("Outra cor…", callback=self.more_colours)
        self.more_menu = rumps.MenuItem("Mais")
        self.position_menu = rumps.MenuItem("Posição no vídeo")
        for pos, label in config.POSITIONS.items():
            self.position_menu.add(rumps.MenuItem(label, callback=partial(self.pick_position, pos)))
        self.more_menu.add(self.position_menu)
        self.more_menu.add(rumps.MenuItem("Piscar para identificar", callback=self.identify))
        self.more_menu.add(rumps.separator)
        self.more_menu.add(rumps.MenuItem("Renomear…", callback=self.rename))
        self.more_menu.add(rumps.MenuItem("Mudar cômodo…", callback=self.change_room))
        self.panel_target = ColorPanelTarget.make(self.panel_colour)

    def _build_settings(self):
        self.settings_menu = rumps.MenuItem("Ajustes")
        self.speed_menu = rumps.MenuItem("Reação ao vídeo")
        for key, label in SPEEDS.items():
            self.speed_menu.add(rumps.MenuItem(label, callback=partial(self.pick_speed, key)))
        self.bright_menu = rumps.MenuItem("Brilho no vídeo")
        for key, label in BRIGHTNESS.items():
            self.bright_menu.add(rumps.MenuItem(label, callback=partial(self.pick_brightness, key)))
        self.bright_menu.add(rumps.separator)
        self.bright_menu.add(rumps.MenuItem("Intensidade máxima"))
        for cap in CAPS:
            self.bright_menu.add(rumps.MenuItem(f"    {int(cap * 100)}%", callback=partial(self.pick_cap, cap)))
        self.sources_menu = rumps.MenuItem("Fontes de vídeo")
        for key, label in SOURCE_NAMES.items():
            self.sources_menu.add(rumps.MenuItem(label, callback=partial(self.toggle_source, key)))
        self.dark_item = rumps.MenuItem("Apagar em cenas escuras", callback=self.toggle_dark)
        self.search_item = rumps.MenuItem("Procurar lâmpadas na rede", callback=lambda _: self._search(silent=False))
        self.login_item = rumps.MenuItem("Abrir e ligar ao iniciar o Mac",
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
        self.selected = lid
        if self.cfg.get("selected") != lid:
            self._set("selected", lid)
        for item in (self.light_header, self.follow_item, self.colour_item, self.white_item, self.level_item,
                     self.more_colours_item, self.more_menu):
            item._menuitem.setHidden_(lid is None)
        if lid:
            self._sync_controls()
        self.cards.set_cards(self._cards())

    def _header_title(self):
        l = self._light()
        return f"{l.get('name') or self.selected}" + (f" · {l['room']}" if l.get("room") else "")

    def _sync_controls(self):
        """Mostra nos controles o estado da lâmpada escolhida."""
        l = self._light()
        self.light_header._menuitem.setTitle_(self._header_title())
        follows = bool(l.get("enabled"))
        self.follow.set_on(follows)
        m = l["manual"]
        if follows:
            self.colour_grid.select(None)
            self.white_grid.select(None)
            self.level.set_value(float(l.get("video_cap", 1.0)))
        else:
            live = self.live.get(self.selected, {})
            same = not live.get("mode") or live.get("mode") == m["mode"]
            if same and m["mode"] == "colour" and live.get("h") is not None:
                same = abs((screen_hue(live["h"]) - m["h"] + 180) % 360 - 180) < 4
            if same and m["mode"] == "white" and live.get("kelvin"):
                same = abs(live["kelvin"] - m["kelvin"]) < 150
            if same and m["mode"] == "colour":
                self.colour_grid.select_value(lambda v: abs(v[0] - m["h"]) < 0.5 and abs(v[1] - m["s"]) < 0.01)
            else:
                self.colour_grid.select(None)
            if same and m["mode"] == "white":
                self.white_grid.select_value(lambda k: k == m["kelvin"])
            else:
                self.white_grid.select(None)
            self.level.set_value(live.get("v", m["v"]) if same else m["v"])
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
            if follows and r:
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
                status = "Segue o vídeo · pausado"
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
            if live.get("error") and not (follows and r and r.running):
                status = "Sem resposta"
            cards.append({"id": lid, "name": l.get("name") or lid, "room": l.get("room", ""),
                          "status": status, "on": bool(on), "rgb": tuple(round(x, 3) for x in rgb),
                          "selected": lid == self.selected})
        return cards

    def _power_card(self, lid):
        self._select(lid)
        on = not self.live.get(lid, {}).get("on", True)
        l = self._light(lid)
        if not on and l.get("enabled"):  # apagar uma lâmpada que segue o vídeo: ela sai do vídeo
            self._unfollow(lid, apply=False)
        self._send(lid, ("power", on))

    def _hover(self, name):
        self.light_header._menuitem.setTitle_(f"{self._header_title()}  →  {name}" if name else self._header_title())

    def _menu_opened(self):
        if time.monotonic() - self.last_read > READ_EVERY:
            self.last_read = time.monotonic()
            self.manual.read_state(self._controllable())

    # ---------- controles da lâmpada escolhida ----------
    def _send(self, lid, action):
        """Manda um comando para a lâmpada e já mostra no cartão."""
        if action[0] != "power" and self._light(lid).get("enabled"):
            self._unfollow(lid, apply=False)
        self.manual.send(lid, self._light(lid), action)
        self._manual_state(lid, None, action)

    def _apply_fixed(self, lid):
        m = self._light(lid)["manual"]
        if m["mode"] == "colour":
            self._send(lid, ("colour", led_hue(m["h"]), m["s"], m["v"]))
        else:
            self._send(lid, ("white", m["v"], m["kelvin"]))

    def _set_fixed(self, **values):
        lid = self.selected
        self.cfg = config.update_light(lid, manual={**self._light(lid)["manual"], **values})
        self._apply_fixed(lid)
        self._sync_controls()

    def pick_colour(self, value):
        self._set_fixed(mode="colour", h=float(value[0]), s=float(value[1]))

    def pick_white(self, kelvin):
        self._set_fixed(mode="white", kelvin=int(kelvin))

    def pick_level(self, v):
        v = max(0.01, min(1.0, v))
        l = self._light()
        if l.get("enabled"):  # seguindo o vídeo: o controle é o brilho desta lâmpada no vídeo
            self.cfg = config.update_light(self.selected, video_cap=v)
            if self.runner:
                self.runner.set_light_value(self.selected, "video_cap", v)
        else:
            self._set_fixed(v=v)

    def more_colours(self, _):
        self.panel_lid = self.selected
        m = self._light()["manual"]
        open_color_panel(self.panel_target, m["h"], m["s"] if m["mode"] == "colour" else 1.0, m["v"],
                         f"AmbiLuz · {self._header_title()}")

    def panel_colour(self, h, s, v):
        if self.panel_lid != self.selected:
            self._select(self.panel_lid)
        self._set_fixed(mode="colour", h=round(h, 1), s=round(s, 3), v=max(0.01, round(v, 3)))

    def set_follow(self, on):
        lid = self.selected
        if on:
            self.cfg = config.update_light(lid, enabled=True)
            if self.runner:
                info = self._light(lid)
                r = self.runner

                def add():
                    self.manual.release(lid)  # a sincronização abre a conexão dela
                    r.add_light(lid, info)
                threading.Thread(target=add, daemon=True).start()
            else:
                self.toggle(None)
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

    def pick_position(self, pos, _):
        self.cfg = config.update_light(self.selected, position=pos)
        if self.runner:
            self.runner.set_position(self.selected, pos)
        self._sync_controls()

    def identify(self, _):
        lid = self.selected
        if self.runner and self.runner.identify(lid):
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
        if not on and self.runner:
            self._stop_runner()
        for lid in lights:
            self.manual.send(lid, lights[lid], ("power", on))
            self._manual_state(lid, None, ("power", on))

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
        self.manual.read_state({k: v for k, v in self._controllable().items() if k in (self.online or ())})
        if silent:
            if not self.cfg["lights"] and not config.load_cloud():
                if rumps.alert("Bem-vindo ao AmbiLuz",
                               "Não achei nenhuma lâmpada que eu já saiba controlar.\n\n"
                               "Lâmpadas Tuya (Elgin Smart, Smart Life…) precisam de uma conta Tuya "
                               "para o AmbiLuz conseguir as chaves. Configurar agora?",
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
                       "Se for lâmpada, adicione no Smart Life vinculado à sua conta Tuya.")
        if report.get("cloud_error"):
            msg.append("Não consegui falar com a nuvem Tuya (usei as chaves já salvas). "
                       "Se você trocou o Access Secret, use Conta Tuya…")
        rumps.alert("Lâmpadas", "\n\n".join(msg) or "Nenhuma lâmpada encontrada.")
        if self.runner:
            self._restart()

    def tuya_account(self, _):
        creds = config.load_cloud() or {}
        while True:
            w = rumps.Window(message=TUYA_HELP, title="Conta Tuya: Access ID", default_text=creds.get("apiKey", ""),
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
        self.searching = True
        self.search_item.title = "Procurando na rede…"

        def work():
            try:
                report = cloud_key.link_account(access_id, secret)
                self._later(lambda: self._search_done(report, silent=False))
            except Exception as e:
                msg = str(e)

                def fail():
                    self.searching = False
                    self.search_item.title = "Procurar lâmpadas na rede"
                    rumps.alert("Conta Tuya", f"{msg}\n\nConfira o data center do projeto, se a conta "
                                "Smart Life foi vinculada e se as lâmpadas aparecem na aba Devices.")
                self._later(fail)
        threading.Thread(target=work, daemon=True).start()

    # ---------- sincronização com o vídeo ----------
    def toggle(self, _):
        if self.runner:
            self._stop_runner()
            return
        self.cfg = config.load()
        if not self._controllable():
            if rumps.alert("AmbiLuz", "Nenhuma lâmpada ainda.", ok="Procurar lâmpadas", cancel="Depois"):
                if config.load_cloud() or self.cfg["lights"]:
                    self._search(silent=False)
                else:
                    self.tuya_account(None)
            return
        if not config.is_configured(self.cfg):  # nenhuma segue o vídeo: todas passam a seguir
            for lid in self._controllable():
                self.cfg = config.update_light(lid, enabled=True)
            if self.selected:
                self._sync_controls()
        self.toggle_item.state = True
        self.title = "⏳"
        self.status_item.title = "Conectando às lâmpadas…"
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
        self.toggle_item.state = False
        self.title = IDLE
        self.status_item.title = "Sincronização desligada"

    def _restart(self):
        self._stop_runner()
        self._once(2.5, lambda: self.runner or self.toggle(None))

    def _start(self, runner):
        try:
            self.manual.release()  # a sincronização abre as próprias conexões
            runner.start()
            if runner is not self.runner:  # desligaram enquanto conectava
                runner.stop()
                return
            self._save_learned(runner)
        except Exception as e:
            if runner is self.runner:
                self.failed = str(e)

    def refresh(self, _):
        while not self.ui.empty():
            try:
                self.ui.get_nowait()()
            except Exception as e:
                print(f"[AmbiLuz] erro no menu: {e!r}", flush=True)
        self.cards.set_cards(self._cards())
        if self.failed:
            err, self.failed = self.failed, None
            self.runner = None
            self.toggle_item.state = False
            self.title = IDLE
            self.status_item.title = "Sincronização desligada"
            rumps.alert("AmbiLuz", "Não consegui falar com nenhuma lâmpada que segue o vídeo.\n\n"
                        "Elas estão ligadas no interruptor e no mesmo Wi-Fi do Mac?\n\n"
                        f"Detalhe: {err}")
            return
        r = self.runner
        notice = self.notice and self.notice[1] > time.monotonic() and self.notice[0]
        if r is None:
            status = notice or "Sincronização desligada"
            if self.status_item.title != status:
                self.status_item.title = status
            return
        if not r.running:
            return
        on, off = r.names()
        count = plural(len(on), "lâmpada", "lâmpadas") + (f", {len(off)} sem resposta" if off else "")
        if r.errors:
            self.title, status = "⚠️", "Uma lâmpada não responde, tentando de novo…"
        elif not r.watching:
            self.title, status = WAITING, f"Esperando um vídeo · {count}"
        elif r.drm_warning:
            self.title, status = "⚠️", f"{r.watching}: tela preta (vídeo protegido contra captura)"
        elif r.dark:
            self.title, status = "🌑", f"{r.watching}: cena escura, lâmpadas apagadas"
        else:
            self.title, status = hue_emoji(*r.current), f"Sincronizando com {r.watching} · {count}"
        status = notice or status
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

    def pick_cap(self, cap, _):
        self._set("max_brightness", cap)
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
        self._set("autostart", LOGIN_AGENT.exists())
        self._sync_checks()

    def quit_app(self, _):
        if self.runner:
            self.runner.stop()
            self._save_learned(self.runner)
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
