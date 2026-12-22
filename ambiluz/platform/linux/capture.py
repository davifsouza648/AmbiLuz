"""Imagem dos monitores no Wayland: portal ScreenCast e PipeWire, lidos com o GStreamer.

O Plasma pergunta uma vez o que o AmbiLuz pode ver; com "permitir restaurar" marcado, o
portal devolve um código que vale para a próxima vez (uma só: vem outro a cada início).

A captura liga quando alguém pede um quadro e desliga sozinha depois de IDLE_STOP segundos
sem pedidos. Se o usuário negar ou parar o compartilhamento, só volta com retry()."""
from __future__ import annotations

import itertools
import os
import threading
import time

import numpy as np
from gi.repository import Gio, GLib

from ... import config
from . import bus

PORTAL, PORTAL_PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
SCREENCAST, REQUEST = "org.freedesktop.portal.ScreenCast", "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"
MONITOR, HIDDEN_CURSOR, PERSIST = 1, 1, 2

FRAME_W = 640        # largura do quadro lido de cada monitor
MAX_FPS = 15         # o mesmo que o motor de cor analisa
IDLE_STOP = 15.0     # s sem ninguém pedir quadros até parar a captura
ASK_TIMEOUT = 300    # s esperando a resposta do usuário no diálogo do Plasma
ERROR_RETRY = 10.0   # s entre tentativas depois de uma falha (não vale para permissão negada)


class PortalError(Exception):
    pass


class Denied(PortalError):
    pass


_tokens = itertools.count(1)
_registered = False


def _register_app():
    """Diz ao portal quem é o app, para a permissão valer igual pelo menu, no login ou pelo terminal.
    Só funciona com o .desktop instalado; sem ele, a permissão fica ligada a quem abriu o processo."""
    global _registered
    if not _registered:
        _registered = True
        try:
            bus.call(PORTAL, PORTAL_PATH, "org.freedesktop.host.portal.Registry", "Register",
                     GLib.Variant("(sa{sv})", (bus.APP_ID, {})))
        except GLib.Error:
            pass


class Portal:
    """Uma sessão ScreenCast. open() bloqueia até o usuário responder; close() pode vir de outra thread."""

    def __init__(self, on_closed):
        self.on_closed = on_closed   # o usuário parou o compartilhamento
        self.session = None
        self.request = None
        self.closed = threading.Event()
        self.subscription = None

    def _call(self, method, signature, *args, **options):
        """Chama um método que responde pelo objeto Request e espera a resposta."""
        token = f"ambiluz{os.getpid()}_{next(_tokens)}"
        sender = bus.session().get_unique_name()[1:].replace(".", "_")
        path = f"{PORTAL_PATH}/request/{sender}/{token}"
        got, answer = threading.Event(), []

        def on_response(conn, s, p, i, signal, params):
            answer.append(params.unpack())
            got.set()
        sub = bus.run(lambda: bus.session().signal_subscribe(
            PORTAL, REQUEST, "Response", path, None, Gio.DBusSignalFlags.NONE, on_response))
        try:
            options["handle_token"] = GLib.Variant("s", token)
            self.request = path
            bus.call(PORTAL, PORTAL_PATH, SCREENCAST, method, GLib.Variant(signature, (*args, options)))
            end = time.monotonic() + ASK_TIMEOUT
            while not got.wait(0.2):
                if self.closed.is_set() or time.monotonic() > end:
                    raise PortalError("cancelado")
        except GLib.Error as e:
            raise PortalError(f"{method}: {e.message}") from None
        finally:
            self.request = None
            bus.session().signal_unsubscribe(sub)
        code, results = answer[0]
        if code == 1:
            raise Denied("a permissão para ver a tela foi negada")
        if code:
            raise PortalError(f"{method}: o portal encerrou o pedido")
        return results

    def open(self, restore_token=None):
        """(descritor do PipeWire, [(nó, posição, tamanho)], novo código de restauração)."""
        _register_app()
        r = self._call("CreateSession", "(a{sv})",
                       session_handle_token=GLib.Variant("s", f"ambiluz{os.getpid()}_{next(_tokens)}"))
        self.session = r["session_handle"]
        self.subscription = bus.run(lambda: bus.session().signal_subscribe(
            PORTAL, SESSION, "Closed", self.session, None, Gio.DBusSignalFlags.NONE,
            lambda *a: self.on_closed()))
        options = {"types": GLib.Variant("u", MONITOR), "multiple": GLib.Variant("b", True),
                   "cursor_mode": GLib.Variant("u", HIDDEN_CURSOR), "persist_mode": GLib.Variant("u", PERSIST)}
        if restore_token:
            options["restore_token"] = GLib.Variant("s", restore_token)
        self._call("SelectSources", "(oa{sv})", self.session, **options)
        r = self._call("Start", "(osa{sv})", self.session, "")
        streams = [(node, tuple(p.get("position", (0, 0))), tuple(p.get("size", (0, 0)))) for node, p in r["streams"]]
        if not streams:
            raise Denied("nenhum monitor foi escolhido")
        reply, fds = bus.session().call_with_unix_fd_list_sync(
            PORTAL, PORTAL_PATH, SCREENCAST, "OpenPipeWireRemote", GLib.Variant("(oa{sv})", (self.session, {})),
            None, Gio.DBusCallFlags.NONE, 5000, None, None)
        return fds.get(reply.unpack()[0]), streams, r.get("restore_token")

    def close(self):
        self.closed.set()
        if self.subscription:
            bus.session().signal_unsubscribe(self.subscription)
            self.subscription = None
        for path, iface in ((self.request, REQUEST), (self.session, SESSION)):
            if path:
                try:
                    bus.call(PORTAL, path, iface, "Close")
                except GLib.Error:
                    pass
        self.session = None


class MonitorStream:
    """Um monitor: o quadro mais recente, reduzido para FRAME_W de largura."""

    def __init__(self, fd, node, position, size):
        import gi
        gi.require_version("Gst", "1.0")
        gi.require_version("GstApp", "1.0")
        from gi.repository import Gst, GstApp  # noqa: F401  (GstApp registra o try_pull_sample)
        Gst.init(None)
        self.Gst = Gst
        self.position, self.size = position, size   # no espaço do compositor, não em pixels
        self.frame = None
        # Limitar os quadros já no KWin poupa a GPU. Altura fixa e sem bordas porque o KWin informa
        # uma proporção de pixel absurda (1/2147483647), e o videoscale tentaria compensar.
        height = max(2, round(FRAME_W * size[1] / size[0] / 2) * 2) if all(size) else FRAME_W * 9 // 16
        self.pipeline = Gst.parse_launch(
            f"pipewiresrc fd={fd} path={node} ! video/x-raw,framerate=0/1,max-framerate={MAX_FPS}/1 "
            f"! videorate drop-only=true max-rate={MAX_FPS} ! videoscale add-borders=false ! videoconvert "
            f"! video/x-raw,format=RGB,width={FRAME_W},height={height} "
            "! appsink name=sink max-buffers=1 drop=true sync=false")
        self.sink = self.pipeline.get_by_name("sink")
        self.pipeline.set_state(Gst.State.PLAYING)

    def latest(self):
        """O último quadro (uint8, h x w x 3) ou None. Nunca espera: com a tela parada o KWin não
        manda quadros, e o anterior continua valendo."""
        sample = self.sink.try_pull_sample(0)
        if sample is not None:
            caps = sample.get_caps().get_structure(0)
            w, h = caps.get_value("width"), caps.get_value("height")
            buf = sample.get_buffer()
            ok, info = buf.map(self.Gst.MapFlags.READ)
            if ok:
                try:   # cada linha pode ter uma sobra no fim (stride)
                    data = np.frombuffer(info.data, np.uint8)
                    self.frame = data.reshape(h, len(data) // h)[:, :w * 3].reshape(h, w, 3).copy()
                finally:
                    buf.unmap(info)
        return self.frame

    def error(self):
        types = self.Gst.MessageType.ERROR | self.Gst.MessageType.EOS
        m = self.pipeline.get_bus().pop_filtered(types)
        if m is None:
            return None
        return m.parse_error()[0].message if m.type == self.Gst.MessageType.ERROR else "a captura terminou"

    def stop(self):
        self.pipeline.set_state(self.Gst.State.NULL)


class ScreenCast:
    """state: off | starting | on | denied | stopped (o usuário parou) | error."""

    def __init__(self):
        self.lock = threading.RLock()
        self.state = "off"
        self.message = None
        self.streams: list[MonitorStream] = []
        self.portal: Portal | None = None
        self.fd = None
        self.last_use = 0.0
        self.failed_at = -ERROR_RETRY
        self.watchdog = None

    @property
    def token_path(self):
        return config.DATA_DIR / "screencast.json"

    def authorized(self) -> bool:
        """Já dá para capturar sem o Plasma perguntar nada."""
        return self.state == "on" or bool(self._token())

    def _token(self):
        return config._read(self.token_path, {}).get("restore_token")

    def request(self):
        """Liga a captura, se estiver desligada. Não espera."""
        with self.lock:
            self.last_use = time.monotonic()
            again = self.state == "error" and self.last_use - self.failed_at > ERROR_RETRY
            if self.state != "off" and not again:
                return
            self.state = "starting"
            self.portal = Portal(on_closed=self._stopped_by_user)
            threading.Thread(target=self._start, args=(self.portal,), daemon=True).start()

    def retry(self):
        """O usuário pediu para tentar de novo depois de negar ou parar."""
        with self.lock:
            if self.state in ("denied", "stopped", "error"):
                self.state = "off"
        self.request()

    def _start(self, portal):
        fd = None
        try:
            fd, streams, token = portal.open(self._token())
            if token:  # o anterior já não vale mais
                config._write(self.token_path, {"restore_token": token})
            streams = [MonitorStream(fd, *s) for s in streams]
        except Exception as e:
            if fd is not None:
                os.close(fd)
            portal.close()
            with self.lock:
                if self.portal is portal:
                    self.portal = None
                    self.state, self.message = ("denied" if isinstance(e, Denied) else "error"), str(e)
                    self.failed_at = time.monotonic()
            print(f"[AmbiLuz] captura de tela: {e}", flush=True)
            return
        with self.lock:
            if self.portal is portal:
                self.streams, self.fd, self.state, self.message = streams, fd, "on", None
                self.last_use = time.monotonic()
                self.watchdog = self.watchdog or bus.later(3000, self._check)
                return
        for s in streams:   # pediram para parar enquanto o usuário respondia
            s.stop()
        os.close(fd)
        portal.close()

    def _check(self):
        """Na thread do D-Bus: desliga se ninguém usa e percebe quando a captura caiu."""
        with self.lock:
            error = next((e for e in (s.error() for s in self.streams) if e), None)
            idle = self.state == "on" and time.monotonic() - self.last_use > IDLE_STOP
        if error:
            print(f"[AmbiLuz] captura de tela: {error}", flush=True)
            self.stop("error", error)
        elif idle:
            self.stop()
        return True

    def _stopped_by_user(self):
        self.stop("stopped", "o compartilhamento da tela foi encerrado")

    def stop(self, state="off", message=None):
        with self.lock:
            streams, self.streams = self.streams, []
            portal, self.portal = self.portal, None
            fd, self.fd = self.fd, None
            self.state, self.message, self.failed_at = state, message, time.monotonic()
        for s in streams:
            s.stop()
        if fd is not None:
            os.close(fd)
        if portal:
            portal.close()

    def frames(self) -> list[tuple]:
        """[(quadro, posição, tamanho)] dos monitores que já têm imagem. Liga a captura se preciso."""
        self.request()
        with self.lock:
            return [(f, s.position, s.size) for s in self.streams if (f := s.latest()) is not None]


screen = ScreenCast()


def crop(frames, x, y, w, h, target_w=160):
    """Recorta a área (no espaço do compositor) no monitor em que ela mais aparece -> RGB float32 (h, w, 3)
    com cerca de target_w de largura, ou None."""
    def shown(position, size):
        dx = min(x + w, position[0] + size[0]) - max(x, position[0])
        dy = min(y + h, position[1] + size[1]) - max(y, position[1])
        return max(0, dx) * max(0, dy)
    if not frames:
        return None
    frame, position, size = max(frames, key=lambda f: shown(f[1], f[2]))
    if shown(position, size) <= 0:
        return None
    kx, ky = frame.shape[1] / size[0], frame.shape[0] / size[1]
    x0, x1 = (int(round(min(max(v - position[0], 0), size[0]) * kx)) for v in (x, x + w))
    y0, y1 = (int(round(min(max(v - position[1], 0), size[1]) * ky)) for v in (y, y + h))
    part = frame[y0:y1, x0:x1]
    if part.shape[0] < 2 or part.shape[1] < 2:
        return None
    step = max(1, part.shape[1] // target_w)
    return part[::step, ::step].astype(np.float32) / 255.0
