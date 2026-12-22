"""O app do Spotify no Linux, pelo MPRIS (D-Bus). Serve para o pacote nativo e o Flatpak.

O Spotify avisa quando algo muda; por segurança, o estado é lido de novo a cada REFRESH s."""
from __future__ import annotations

import threading
import time

import numpy as np
from gi.repository import Gio, GLib

from ..common import Track
from . import bus

APP = "spotify"      # nome do app no PipeWire
NAME, PATH = "org.mpris.MediaPlayer2.spotify", "/org/mpris/MediaPlayer2"
PLAYER, PROPERTIES = "org.mpris.MediaPlayer2.Player", "org.freedesktop.DBus.Properties"
STATES = {"Playing": "playing", "Paused": "paused", "Stopped": "stopped"}
REFRESH = 5.0
MAX_IMAGE = 10_000_000


def parse(status, metadata) -> tuple:
    """(estado, Track ou None) a partir das propriedades do MPRIS."""
    m = metadata or {}
    track = None
    if m.get("mpris:trackid"):
        artist = m.get("xesam:artist") or []
        track = Track(str(m["mpris:trackid"]), str(m.get("xesam:title") or ""),
                      ", ".join(artist) if isinstance(artist, (list, tuple)) else str(artist),
                      str(m.get("mpris:artUrl") or ""))
    return STATES.get(status, "stopped"), track


class Player:
    def __init__(self):
        self.props = None          # {"PlaybackStatus", "Metadata"}, ou None com o Spotify fechado
        self.read_at = 0.0
        self.changed = threading.Event()
        self.watching = False

    def _watch(self):
        self.watching = True
        bus.run(lambda: bus.session().signal_subscribe(
            NAME, PROPERTIES, "PropertiesChanged", PATH, PLAYER, Gio.DBusSignalFlags.NONE, self._on_change))
        bus.run(lambda: bus.session().signal_subscribe(
            "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus", NAME,
            Gio.DBusSignalFlags.NONE, self._on_owner))

    def _on_change(self, conn, sender, path, iface, signal, params):
        _, values, _ = params.unpack()
        if self.props is not None:
            self.props = {**self.props, **values}
            self.changed.set()

    def _on_owner(self, *_):   # abriu ou fechou
        self.read_at = 0.0
        self.changed.set()

    def read(self):
        if not self.watching:
            self._watch()
        now = time.monotonic()
        if now - self.read_at >= REFRESH:
            self.read_at = now
            try:
                self.props, = bus.call(NAME, PATH, PROPERTIES, "GetAll", GLib.Variant("(s)", (PLAYER,)), 3000,
                                       Gio.DBusCallFlags.NO_AUTO_START).unpack()
            except GLib.Error as e:
                if bus.error_name(e) in ("org.freedesktop.DBus.Error.ServiceUnknown",
                                         "org.freedesktop.DBus.Error.NameHasNoOwner"):
                    self.props = None
                else:              # ocupado ou abrindo: vale o anterior
                    return None, None
        if self.props is None:
            return "closed", None
        return parse(self.props.get("PlaybackStatus"), self.props.get("Metadata"))


_player = Player()


def now_playing():
    return _player.read()


def wait_change(timeout: float):
    """Espera o Spotify mudar, ou no máximo timeout segundos."""
    _player.changed.wait(timeout)
    _player.changed.clear()


def download(url) -> bytes:
    import requests
    with requests.get(url, timeout=8, stream=True) as r:
        r.raise_for_status()
        data = r.raw.read(MAX_IMAGE + 1, decode_content=True)
    if len(data) > MAX_IMAGE:
        raise ValueError("imagem grande demais")
    return data


def decode_image(data, size=48) -> np.ndarray:
    """Imagem (JPEG/PNG) -> RGB float (size, size, 3)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    img = QImage.fromData(bytes(data))
    if img.isNull():
        raise ValueError("imagem inválida")
    img = img.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(img.constBits(), np.uint8).reshape(size, img.bytesPerLine())
    return rows[:, :size * 3].reshape(size, size, 3).astype(np.float32) / 255.0
