"""D-Bus da sessão, com uma thread e um GLib.MainContext só do AmbiLuz: não disputa com o
laço de eventos do Qt, que usa o contexto padrão."""
from __future__ import annotations

import threading

from gi.repository import Gio, GLib

APP_ID = "local.ambiluz.app"

_lock = threading.Lock()
_context = None
_thread = None
_connection = None


def context() -> GLib.MainContext:
    """O contexto em que chegam os sinais e as chamadas do D-Bus (a thread sobe no primeiro uso)."""
    global _context, _thread
    with _lock:
        if _context is None:
            ctx = GLib.MainContext.new()
            ready = threading.Event()

            def run():
                ctx.push_thread_default()
                ready.set()
                GLib.MainLoop.new(ctx, False).run()
            _thread = threading.Thread(target=run, daemon=True, name="ambiluz-dbus")
            _thread.start()
            ready.wait()
            _context = ctx
        return _context


def run(fn, timeout: float = 10.0):
    """Executa fn na thread do D-Bus e devolve o resultado (ou relança a exceção)."""
    ctx = context()
    if threading.current_thread() is _thread:
        return fn()
    box, done = {}, threading.Event()

    def work(*_):
        try:
            box["value"] = fn()
        except BaseException as e:
            box["error"] = e
        done.set()
        return GLib.SOURCE_REMOVE
    source = GLib.idle_source_new()
    source.set_callback(work)
    source.attach(ctx)
    if not done.wait(timeout):
        raise TimeoutError("o D-Bus não respondeu")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def later(ms: int, fn):
    """Chama fn na thread do D-Bus daqui a ms milissegundos; repete enquanto fn devolver True."""
    source = GLib.timeout_source_new(ms)
    source.set_callback(lambda *_: bool(fn()))
    source.attach(context())
    return source


def session() -> Gio.DBusConnection:
    """A conexão do app. Guardada: o GLib fecha a conexão, com tudo o que foi publicado nela,
    quando ninguém mais tem uma referência."""
    global _connection
    if _connection is None:
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        conn.set_exit_on_close(False)
        _connection = conn
    return _connection


def call(name, path, iface, method, args=None, timeout_ms=5000, flags=Gio.DBusCallFlags.NONE):
    """Chamada síncrona; devolve a tupla de resposta."""
    return session().call_sync(name, path, iface, method, args, None, flags, timeout_ms, None)


def error_name(e: GLib.Error) -> str:
    return Gio.dbus_error_get_remote_error(e) or ""


def export(path: str, xml: str, methods: dict):
    """Publica métodos num objeto D-Bus: {nome: fn(remetente, *argumentos)}. Devolve o registro."""
    def on_call(conn, sender, path, iface, method, params, invocation):
        try:
            result = methods[method](sender, *params.unpack())
        except Exception as e:
            invocation.return_dbus_error(f"{APP_ID}.Error", str(e))
        else:
            invocation.return_value(result)
    info = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
    return run(lambda: session().register_object(path, info, on_call, None, None))


def unexport(registration):
    session().unregister_object(registration)
