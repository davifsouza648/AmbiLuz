"""Janela da conta Tuya: Código do Usuário, QR code com contagem e cancelar."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import cloud_qr, config

TUYA_SITE = "https://platform.tuya.com"
QR_SIZE = 300


def _label(text):
    w = QLabel(text)
    w.setWordWrap(True)
    return w


class AccountDialog(QDialog):
    """linked(sessão) ou keys(access_id, secret) quando o usuário termina."""
    linked = Signal(object)
    keys = Signal(str, str)
    _qr = Signal(object, bytes, float)      # da thread do login: (tentativa, png, validade)
    _done = Signal(object, object)          # (tentativa, sessão ou exceção)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Conta Tuya")
        self.cancel = None                   # Event da tentativa em andamento
        self.expires = 0.0
        self.pages = QStackedWidget()
        for page in (self._code_page(), self._qr_page(), self._keys_page()):
            self.pages.addWidget(page)
        QVBoxLayout(self).addWidget(self.pages)
        self._qr.connect(self._show_qr)
        self._done.connect(self._finished)
        self.timer = QTimer(self, interval=500, timeout=self._tick)
        self.setMinimumWidth(380)

    # ---------- páginas ----------
    def _code_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.addWidget(_label("Lâmpadas Tuya (Elgin Smart, Smart Life…) só aceitam comandos com uma chave que fica na "
                             "nuvem da Tuya. Para o AmbiLuz buscar as chaves:"))
        col.addWidget(_label("1. Coloque as lâmpadas no app Smart Life.\n"
                             "2. No Smart Life, abra Eu → engrenagem → Conta e Segurança e copie o "
                             "Código do Usuário.\n3. Digite o código aqui e escaneie o QR code que vai aparecer."))
        self.code = QLineEdit((config.load_session() or {}).get("user_code", ""))
        self.code.setPlaceholderText("Código do Usuário")
        self.code.setAccessibleName("Código do Usuário")
        self.code.returnPressed.connect(self.start)
        col.addWidget(self.code)
        self.error = _label("")
        self.error.hide()
        col.addWidget(self.error)
        row = QHBoxLayout()
        advanced = QPushButton("Usar Access ID e Secret…")
        advanced.setFlat(True)
        advanced.setAutoDefault(False)
        advanced.clicked.connect(lambda: self.pages.setCurrentIndex(2))
        self.go = QPushButton("Gerar QR code")
        self.go.setDefault(True)
        self.go.clicked.connect(self.start)
        row.addWidget(advanced)
        row.addStretch()
        row.addWidget(self.go)
        col.addLayout(row)
        return page

    def _qr_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        text = _label("No Smart Life, toque no ícone de leitura (canto superior direito), escaneie o código e "
                      "confirme o login.")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.image.setFixedSize(QR_SIZE, QR_SIZE)
        self.image.setAccessibleName("QR code para o Smart Life")
        self.left = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        stop = QPushButton("Cancelar")
        stop.clicked.connect(self.reject)
        col.addWidget(text)
        col.addWidget(self.image, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(self.left)
        col.addWidget(stop, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    def _keys_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.addWidget(_label("Use só se o login por QR code não funcionar. Precisa de uma conta de desenvolvedor:\n\n"
                             "1. No site da Tuya: Cloud → Development → Create Cloud Project (Smart Home, data center "
                             "Western America).\n2. No projeto: Devices → Link App Account, e escaneie o QR code pelo "
                             "Smart Life.\n3. Copie o Access ID e o Access Secret da aba Overview."))
        form = QFormLayout()
        self.access_id = QLineEdit((config.load_cloud() or {}).get("apiKey", ""))
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Access ID", self.access_id)
        form.addRow("Access Secret", self.secret)
        col.addLayout(form)
        row = QHBoxLayout()
        back, site, ok = QPushButton("Voltar"), QPushButton("Abrir site da Tuya"), QPushButton("Buscar lâmpadas")
        back.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(TUYA_SITE)))
        ok.clicked.connect(self._use_keys)
        for b in (back, site, ok):
            b.setAutoDefault(False)
            row.addWidget(b)
        col.addLayout(row)
        return page

    # ---------- login ----------
    def start(self):
        code = self.code.text().strip()
        if not code or self.cancel:
            return
        self.error.hide()
        self.go.setEnabled(False)
        self.go.setText("Gerando…")
        cancel = self.cancel = threading.Event()

        def work():
            try:
                result = cloud_qr.login(code, lambda text, seconds: self._qr.emit(
                    cancel, cloud_qr.qr_png(text), float(seconds)), cancel)
            except Exception as e:
                result = e
            if not cancel.is_set():
                self._done.emit(cancel, result)
        threading.Thread(target=work, daemon=True).start()

    def _show_qr(self, attempt, png, seconds):
        if attempt is not self.cancel:
            return
        pm = QPixmap()
        pm.loadFromData(png)
        ratio = self.devicePixelRatioF()
        pm = pm.scaled(int(QR_SIZE * ratio), int(QR_SIZE * ratio), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.FastTransformation)
        pm.setDevicePixelRatio(ratio)
        self.image.setPixmap(pm)
        self.expires = time.monotonic() + seconds
        self.pages.setCurrentIndex(1)
        self.timer.start()
        self._tick()

    def _tick(self):
        left = max(0, int(self.expires - time.monotonic()))
        self.left.setText(f"Novo código em {left // 60}:{left % 60:02d}" if left else "Trocando o código…")

    def _finished(self, attempt, result):
        if attempt is not self.cancel:
            return
        self._reset()
        if isinstance(result, Exception):
            self.error.setText(str(result))
            self.error.show()
            return
        self.linked.emit(result)
        self.accept()

    def _reset(self):
        self.cancel = None
        self.timer.stop()
        self.image.clear()
        self.go.setEnabled(True)
        self.go.setText("Gerar QR code")
        self.pages.setCurrentIndex(0)

    def _use_keys(self):
        access_id, secret = self.access_id.text().strip(), self.secret.text().strip()
        if access_id and secret:
            self.secret.clear()
            self.keys.emit(access_id, secret)
            self.accept()

    def done(self, result):   # fechar, Esc e Cancelar passam por aqui
        if self.cancel:
            self.cancel.set()
            self._reset()
        super().done(result)
