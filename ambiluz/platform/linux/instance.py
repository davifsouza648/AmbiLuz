"""Uma instância só: a primeira fica com o nome local.ambiluz.app no D-Bus; as outras pedem a
ela para mostrar a janela e saem."""
from __future__ import annotations

from gi.repository import Gio, GLib

from . import bus

PATH, IFACE = "/local/ambiluz/app/instance", "local.ambiluz.app.Instance"
XML = f"""<node><interface name="{IFACE}">
<method name="Show"><arg type="s" direction="in"/></method>
<method name="Quit"/>
</interface></node>"""
DBUS = ("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus")
DO_NOT_QUEUE, PRIMARY, ALREADY_MINE = 4, 1, 4


def claim(on_show, on_quit) -> bool:
    """True se este é o primeiro. on_show(token) e on_quit() são chamados na thread do D-Bus."""
    def reply(fn):
        def method(sender, *args):
            fn(*args)
            return None
        return method
    # publica antes de pedir o nome: quem encontrar o nome já encontra o objeto
    registration = bus.export(PATH, XML, {"Show": reply(on_show), "Quit": reply(on_quit)})
    code, = bus.call(*DBUS, "RequestName", GLib.Variant("(su)", (bus.APP_ID, DO_NOT_QUEUE))).unpack()
    if code in (PRIMARY, ALREADY_MINE):
        return True
    bus.unexport(registration)
    return False


def _ask(method, args=None) -> bool:
    try:
        bus.call(bus.APP_ID, PATH, IFACE, method, args, 3000, Gio.DBusCallFlags.NO_AUTO_START)
        return True
    except GLib.Error:
        return False


def show_other(token: str = "") -> bool:
    """Pede à instância aberta para mostrar a janela. token: permissão do Wayland para ir à frente."""
    return _ask("Show", GLib.Variant("(s)", (token,)))


def quit_other() -> bool:
    return _ask("Quit")
