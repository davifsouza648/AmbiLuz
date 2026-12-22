"""O app do Linux: ícone na bandeja, painel, avisos e saída limpa."""
from __future__ import annotations

import os
import signal
import sys
import threading

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .. import config
from ..controller import Controller, View
from ..platform.linux import instance, kwin
from ..platform.linux.bus import APP_ID
from .account import AccountDialog
from .widgets import draw_bulb, faded, qcolor
from .panel import SHADOW, TITLE, Panel

TICK_MS = 500
TRAY_WAIT_MS = 15000
WARNING = QColor(240, 150, 30)
MUSIC = QColor(30, 200, 95)


def tray_icon(kind: str, rgb, text: QColor) -> QIcon:
    """A lâmpada da bandeja: contorno parada, cheia com a cor do vídeo, com sinal nos outros estados."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    fill = {"video": qcolor(rgb) if rgb else text, "preset": qcolor(rgb) if rgb else text, "music": MUSIC, "warning": WARNING}.get(kind, faded(text, 0.12))
    draw_bulb(p, QRectF(4, 2, 56, 60), fill, text)
    badge = {"warning": "!", "music": "♪", "waiting": "z", "connecting": "…"}.get(kind)
    if badge:
        font = QFont()
        font.setPixelSize(30)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(20, 20, 20) if kind in ("music", "warning") else text)
        p.drawText(QRectF(4, 2, 56, 40), Qt.AlignmentFlag.AlignCenter, badge)
    p.end()
    return QIcon(pm)


class Bridge(QObject):
    """Leva chamadas de outras threads para a da interface."""
    call = Signal(object)
    show = Signal(str)
    quit = Signal()

    def __init__(self):
        super().__init__()
        self.call.connect(lambda fn: fn(), Qt.ConnectionType.QueuedConnection)


class App(View):
    def __init__(self, qt: QApplication, bridge: Bridge):
        self.qt, self.bridge, self.closing = qt, bridge, False
        self.account = None
        self.boxes = {}              # avisos abertos: texto -> caixa
        self.icon_key = None
        self.ctl = Controller(self)
        self.panel = Panel(self.ctl, self.open_account, self.quit, hides=QSystemTrayIcon.isSystemTrayAvailable)
        self.placer = kwin.popup(TITLE, SHADOW)   # encosta o painel na barra do Plasma
        self.tray = QSystemTrayIcon()
        menu = self.menu = QMenu()
        menu.addAction("Abrir", self.show_panel)
        self.all = menu.addAction("Apagar todas", self._toggle_all)
        menu.addSeparator()
        menu.addAction("Sair", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_clicked)
        bridge.show.connect(self.show_panel)
        bridge.quit.connect(self.quit)
        self.timer = QTimer(interval=TICK_MS, timeout=self.tick)

    def start(self, background=False):
        self.placer.start()
        self.tick()
        self.tray.show()
        self.timer.start()
        self.ctl.start()
        if not background:
            self.show_panel()
        else:   # no começo da sessão a bandeja demora a existir; sem ela, o painel fica aberto
            QTimer.singleShot(TRAY_WAIT_MS, lambda: None if QSystemTrayIcon.isSystemTrayAvailable()
                              else self.show_panel())

    # ---------- View ----------
    def post(self, fn):
        self.bridge.call.emit(fn)

    def alert(self, title, text):
        if text in self.boxes or self.closing:
            return
        box = self.boxes[text] = QMessageBox()
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.finished.connect(lambda _: (self.boxes.pop(text, None), box.deleteLater()))
        box.show()

    def welcome(self):
        self.show_panel()   # o painel vazio já explica e oferece o login

    # ---------- ações ----------
    def tick(self):
        if self.closing:
            return
        self.ctl.tick()
        self.panel.refresh()
        s = self.ctl.status()
        text = self.qt.palette().windowText().color()
        rgb = tuple(round(c * 12) / 12 for c in s.rgb) if s.rgb else None   # menos trocas de ícone
        key = (s.kind, rgb, text.rgba())
        if key != self.icon_key:
            self.icon_key = key
            self.tray.setIcon(tray_icon(s.kind, rgb, text))
        tip = f"AmbiLuz\n{s.text}"
        if self.tray.toolTip() != tip:
            self.tray.setToolTip(tip)
        lights = bool(self.ctl.controllable())
        self.all.setEnabled(lights)
        self.all.setText("Apagar todas" if not lights or self.ctl.any_on() else "Acender todas")

    def _toggle_all(self):
        self.ctl.toggle_all()
        self.tick()

    def _tray_clicked(self, reason):
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return
        if self.panel.isVisible():
            self.panel.hide()
        elif not self.panel.just_hidden():
            self.show_panel()

    def show_panel(self, token=""):
        if self.closing:
            return
        if token:   # o Qt usa e apaga a variável ao pedir o foco
            os.environ["XDG_ACTIVATION_TOKEN"] = token
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()

    def open_account(self):
        if self.account is None:
            self.account = AccountDialog()
            self.account.linked.connect(self.ctl.link_session)
            self.account.keys.connect(self.ctl.link_access_id)
        self.panel.hide()
        self.account.show()
        self.account.raise_()
        self.account.activateWindow()

    def quit(self):
        """Devolve as lâmpadas à luz normal em outra thread, para a interface não travar, e sai."""
        if self.closing:
            return
        self.closing = True
        self.timer.stop()
        if self.account:
            self.account.reject()
        self.panel.hide()
        self.tray.hide()
        self.placer.stop()

        def work():
            try:
                self.ctl.shutdown()
            finally:
                self.bridge.call.emit(self.qt.quit)
        threading.Thread(target=work, daemon=True).start()
        QTimer.singleShot(10000, self.qt.quit)   # uma lâmpada que não responde não segura a saída


def _setup_log():
    """Aberto sem terminal, as mensagens vão para o arquivo de log (até 1 MB, depois roda)."""
    if sys.stderr is not None and sys.stderr.isatty():
        return
    log = config.LOG_PATH
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 1_000_000:
            log.replace(log.with_suffix(".log.1"))
        sys.stdout = sys.stderr = open(log, "a", buffering=1, encoding="utf-8")
    except OSError:
        pass


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--sair" in argv:
        return 0 if instance.quit_other() else 1
    bridge = Bridge()
    if not instance.claim(bridge.show.emit, bridge.quit.emit):
        if "--segundo-plano" not in argv:
            instance.show_other(os.environ.get("XDG_ACTIVATION_TOKEN", ""))
        return 0
    _setup_log()
    qt = QApplication(["ambiluz"])
    qt.setApplicationName("AmbiLuz")
    qt.setDesktopFileName(APP_ID)
    qt.setWindowIcon(QIcon.fromTheme(APP_ID, tray_icon("idle", None, qt.palette().windowText().color())))
    qt.setQuitOnLastWindowClosed(False)
    app = App(qt, bridge)
    for s in (signal.SIGINT, signal.SIGTERM):   # o timer do app dá ao Python a chance de tratar
        signal.signal(s, lambda *_: bridge.quit.emit())
    app.start(background="--segundo-plano" in argv)
    return qt.exec()
