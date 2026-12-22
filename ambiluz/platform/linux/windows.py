"""Janelas no KDE com Wayland: um script do KWin conta quais estão na tela.

No Wayland um app não enxerga as janelas dos outros. O KWin aceita scripts por D-Bus, e o
kwin_windows.js manda a lista a cada mudança. A imagem vem da captura do monitor (capture.py),
recortada na área da janela."""
from __future__ import annotations

import atexit
import json
import os
import tempfile
import threading
from pathlib import Path

import numpy as np
from gi.repository import Gio, GLib

from ..common import Window
from . import bus, capture

# Nomes que o KWin dá às janelas (resourceClass em minúsculas) -> nome para mostrar.
# Vistos na tela: firefox, brave-browser, com.stremio.stremio (Flatpak) e spotify (Flatpak).
# Os outros vêm do .desktop oficial de cada app (StartupWMClass ou o próprio id). Para conferir
# um: python -m ambiluz.platform.linux.windows, com o app aberto.
PLAYERS = {"vlc": "VLC", "org.videolan.vlc": "VLC", "mpv": "mpv", "io.mpv.mpv": "mpv",
           "haruna": "Haruna", "org.kde.haruna": "Haruna"}
BROWSERS = {"firefox": "Firefox", "org.mozilla.firefox": "Firefox", "brave-browser": "Brave",
            "com.brave.browser": "Brave", "google-chrome": "Google Chrome", "com.google.chrome": "Google Chrome",
            "chromium": "Chromium", "chromium-browser": "Chromium", "org.chromium.chromium": "Chromium"}
STREMIO = {"com.stremio.stremio"}
SPOTIFY = {"spotify", "com.spotify.client"}
# nunca são "vídeo em tela cheia"
IGNORE = {"plasmashell", "org.kde.konsole", "org.kde.dolphin", "org.kde.spectacle", "code",
          bus.APP_ID}
PLAYERS_HINT = "VLC, mpv, Haruna…"

SCRIPT = "ambiluz-windows"
KWIN, SCRIPTING = "org.kde.KWin", "org.kde.kwin.Scripting"
PATH = "/local/ambiluz/app"
XML = f"""<node><interface name="{bus.APP_ID}">
  <method name="WindowsChanged"><arg type="s" direction="in"/></method>
</interface></node>"""


def app_label(app: str) -> str:
    return PLAYERS.get(app) or BROWSERS.get(app) or app


class WindowList:
    """Mantém a lista de janelas atualizada pelo script do KWin."""

    def __init__(self, script: str = SCRIPT):
        self.script = script
        self.windows = []        # tudo o que aparece na tela, da frente para trás (com painéis)
        self.ready = threading.Event()
        self.registration = None
        self.watch = None
        self.kwin = None         # endereço do KWin: só ele pode mandar a lista
        self.error = None

    def start(self):
        self.registration = bus.export(PATH, XML, {"WindowsChanged": self._changed})
        # carrega agora e de novo se o KWin reiniciar
        self.watch = bus.run(lambda: Gio.bus_watch_name_on_connection(
            bus.session(), KWIN, Gio.BusNameWatcherFlags.NONE, self._kwin_up, self._kwin_down))

    def stop(self):
        if self.watch is None:
            return
        Gio.bus_unwatch_name(self.watch)
        self.watch = None
        try:
            self._unload()
        except GLib.Error:
            pass
        bus.unexport(self.registration)

    def _kwin_down(self, conn, name):
        self.windows, self.kwin = [], None

    def _kwin_up(self, conn, name, owner):
        self.kwin = owner
        try:
            self._load()
            self.error = None
        except (GLib.Error, OSError) as e:
            self.error = str(e)
            print(f"[AmbiLuz] não consegui ler as janelas do KWin: {e}", flush=True)

    def _unload(self):
        bus.call(KWIN, "/Scripting", SCRIPTING, "unloadScript", GLib.Variant("(s)", (self.script,)))

    def _load(self):
        self._unload()   # pode ter sobrado de um AmbiLuz que não fechou direito
        source = (Path(__file__).parent / "kwin_windows.js").read_text(encoding="utf-8")
        fd, path = tempfile.mkstemp(prefix="ambiluz-", suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(source.replace("@NAME@", bus.session().get_unique_name()))
            number, = bus.call(KWIN, "/Scripting", SCRIPTING, "loadScript",
                               GLib.Variant("(ss)", (path, self.script))).unpack()
            if number < 0:
                raise OSError("o KWin recusou o script")
            bus.call(KWIN, f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
        finally:
            os.unlink(path)

    def _changed(self, sender, data):
        if sender == self.kwin:
            self.windows = json.loads(data)
            self.ready.set()


_list = None
_lock = threading.Lock()


def _all() -> list[dict]:
    global _list
    with _lock:
        if _list is None:
            _list = WindowList()
            _list.start()
            atexit.register(_list.stop)
    _list.ready.wait(2)
    return _list.windows


def _window(d) -> Window:
    return Window(d["id"], d["app"].lower(), d["title"], *d["client"], d["fullscreen"])


def list_windows() -> list[Window]:
    return [_window(d) for d in _all() if d["normal"]]


def _find(window_id):
    """(janela, o que está por cima dela)"""
    windows = _all()
    for i, d in enumerate(windows):
        if d["id"] == window_id:
            return d, windows[:i]
    return None, []


def _overlays(rect, above):
    """Áreas (x0, y0, x1, y1), de 0 a 1 dentro de rect, tapadas pelas janelas de cima."""
    x, y, w, h = rect
    for d in above:
        ax, ay, aw, ah = d["frame"]
        x0, x1 = max(0.0, (ax - x) / w), min(1.0, (ax + aw - x) / w)
        y0, y1 = max(0.0, (ay - y) / h), min(1.0, (ay + ah - y) / h)
        if x1 > x0 and y1 > y0:
            yield x0, y0, x1, y1


def _paint(array, overlays, value):
    h, w = array.shape[:2]
    for x0, y0, x1, y1 in overlays:
        array[int(y0 * h):int(np.ceil(y1 * h)), int(x0 * w):int(np.ceil(x1 * w))] = value


def covered(window_id, box=(0.0, 0.0, 1.0, 1.0)) -> float:
    """Quanto de uma parte da janela (x0, y0, x1, y1 de 0 a 1) está tapado por outras, de 0 a 1."""
    d, above = _find(window_id)
    if d is None or box[2] <= box[0] or box[3] <= box[1]:
        return 1.0
    x, y, w, h = d["client"]
    part = (x + box[0] * w, y + box[1] * h, (box[2] - box[0]) * w, (box[3] - box[1]) * h)
    grid = np.zeros((36, 64), bool)
    _paint(grid, _overlays(part, above), True)
    return float(grid.mean())


def grab_window(window_id, target_w: int = 160):
    """A área da janela no monitor. O que estiver por cima fica preto, para não contar como cor
    nem como movimento; com mais da metade tapada, None."""
    d, above = _find(window_id)
    if d is None or not d["client"][2] or not d["client"][3] or covered(window_id) > 0.5:
        return None
    rgb = capture.crop(capture.screen.frames(), *d["client"], target_w)
    if rgb is not None:
        _paint(rgb, _overlays(d["client"], above), 0.0)
    return rgb


def capture_state() -> str:
    """ok | denied (o usuário negou) | stopped (parou o compartilhamento) | error"""
    state = capture.screen.state
    return state if state in ("denied", "stopped", "error") else "ok"


def can_grab() -> bool:
    """Dá para capturar sem o sistema perguntar nada ao usuário."""
    return capture.screen.authorized()


def prepare_capture(retry=False):
    """Pede a permissão agora, se ainda não houver. retry: também depois de o usuário ter negado."""
    (capture.screen.retry if retry else capture.screen.request)()


if __name__ == "__main__":  # python -m ambiluz.platform.linux.windows: diagnóstico
    _list = WindowList("ambiluz-diagnostico")
    _list.start()
    _list.ready.wait(3)
    for d in _list.windows:
        w = _window(d)
        print(f"{w.app:28} {w.w:5.0f}x{w.h:<5.0f} em {w.x:.0f},{w.y:.0f}"
              f"{' tela cheia' if w.fullscreen else ''}{'' if d['normal'] else ' (painel ou aviso)'}")
    _list.stop()
