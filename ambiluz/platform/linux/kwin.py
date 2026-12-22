"""Scripts do KWin: carregar, trocar e descarregar por D-Bus."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from gi.repository import Gio, GLib

from . import bus

KWIN, SCRIPTING = "org.kde.KWin", "org.kde.kwin.Scripting"


class Script:
    """Um script carregado enquanto o app estiver aberto, e de novo se o KWin reiniciar.

    values: {nome: valor} para trocar os @NOME@ do arquivo; pode ser uma função."""

    def __init__(self, name: str, file: str, values, on_up=None, on_down=None):
        self.name, self.file, self.values = name, file, values
        self.on_up, self.on_down = on_up, on_down
        self.watch = None
        self.error = None

    def start(self):
        self.watch = bus.run(lambda: Gio.bus_watch_name_on_connection(
            bus.session(), KWIN, Gio.BusNameWatcherFlags.NONE, self._up, self._down))

    def stop(self):
        if self.watch is None:
            return
        Gio.bus_unwatch_name(self.watch)
        self.watch = None
        try:
            self._unload()
        except GLib.Error:
            pass

    def _up(self, conn, name, owner):
        if self.on_up:
            self.on_up(owner)
        try:
            self._load()
            self.error = None
        except (GLib.Error, OSError) as e:
            self.error = str(e)
            print(f"[AmbiLuz] o KWin não carregou {self.file}: {e}", flush=True)

    def _down(self, conn, name):
        if self.on_down:
            self.on_down()

    def _unload(self):
        bus.call(KWIN, "/Scripting", SCRIPTING, "unloadScript", GLib.Variant("(s)", (self.name,)))

    def _load(self):
        self._unload()   # pode ter sobrado de um AmbiLuz que não fechou direito
        source = (Path(__file__).parent / self.file).read_text(encoding="utf-8")
        for key, value in (self.values() if callable(self.values) else self.values).items():
            source = source.replace(f"@{key}@", str(value))
        fd, path = tempfile.mkstemp(prefix="ambiluz-", suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(source)
            number, = bus.call(KWIN, "/Scripting", SCRIPTING, "loadScript",
                               GLib.Variant("(ss)", (path, self.name))).unpack()
            if number < 0:
                raise OSError("o KWin recusou o script")
            bus.call(KWIN, f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
        finally:
            os.unlink(path)


def popup(title: str, shadow: int) -> Script:
    """O script que encosta o painel na barra do Plasma."""
    return Script("ambiluz-painel", "kwin_popup.js", {"APP": bus.APP_ID, "TITLE": title, "SHADOW": shadow})
