"""A janela: um cartão por lâmpada e, embaixo, os controles da lâmpada escolhida."""
from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QPushButton, QScrollArea, QSlider,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

from .. import config
from ..capture import SOURCE_NAMES
from ..labels import BRIGHTNESS, SPEEDS, colour_name
from ..platform.linux import autostart
from .widgets import ColorWheel, Elided, LightCards, Switch, WhiteList

LEVEL_LABEL = {"video": "Brilho no vídeo", "music": "Brilho das batidas", "fixed": "Brilho"}


def _button(text, menu):
    b = QToolButton()
    b.setText(text)
    b.setMenu(menu)
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    b.setAutoRaise(True)
    return b


def _choices(menu, options, pick):
    """Itens de escolha única: {chave: ação}."""
    group, actions = QActionGroup(menu), {}
    for key, label in options.items():
        a = menu.addAction(label)
        a.setCheckable(True)
        group.addAction(a)
        a.triggered.connect(lambda _=False, k=key: pick(k))
        actions[key] = a
    return actions


class MainWindow(QWidget):
    def __init__(self, ctl, on_account, on_quit, hides=lambda: True):
        super().__init__()
        self.ctl, self.on_account, self.on_quit, self.hides = ctl, on_account, on_quit, hides
        self.shown_id = None          # lâmpada cujos controles estão na tela
        self.count = None             # quantos cartões cabiam na última medida da janela
        self.setWindowTitle("AmbiLuz")
        self.setMinimumWidth(380)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.retry = QPushButton("Tentar de novo")
        self.retry.clicked.connect(self._do(ctl.retry_capture))
        self.cards = LightCards()
        self.cards.selected.connect(self._act(ctl.select))
        self.cards.power.connect(self._act(ctl.toggle_power))
        scroll = self.scroll = QScrollArea()
        scroll.setWidget(self.cards)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.empty = QLabel("Nenhuma lâmpada ainda.\n\nLâmpadas Tuya, Elgin Smart e Smart Life: entre com a conta "
                            "do app.\nLâmpadas WiZ: basta procurar na rede.")
        self.empty.setWordWrap(True)
        self.enter = QPushButton("Entrar com a conta Tuya…")
        self.enter.clicked.connect(on_account)
        self.look = QPushButton("Procurar na rede")
        self.look.clicked.connect(self._do(ctl.search))

        col = QVBoxLayout(self)
        col.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(self.status, 1)
        top.addWidget(self.retry)
        col.addLayout(top)
        col.addWidget(scroll)
        for w in (self.empty, self.enter, self.look):
            col.addWidget(w)
        col.addWidget(self._panel())
        col.addStretch()
        bottom = QHBoxLayout()
        self.all = QPushButton("Apagar todas")
        self.all.clicked.connect(self._do(ctl.toggle_all))
        bottom.addWidget(self.all)
        bottom.addStretch()
        bottom.addWidget(_button("Ajustes", self._settings_menu()))
        col.addLayout(bottom)

    # ---------- montagem ----------
    def _act(self, fn):
        """Liga um sinal a uma ação do controlador e redesenha em seguida."""
        def run(*args):
            fn(*args)
            self.refresh()
        return run

    def _do(self, fn):
        """O mesmo, para botões e menus: ignora o "marcado" que o Qt manda junto."""
        return lambda *_: self._act(fn)()

    def _panel(self):
        ctl, panel = self.ctl, QWidget()
        self.panel = panel
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        self.name = Elided()
        bold = self.name.font()
        bold.setBold(True)
        self.name.setFont(bold)
        head.addWidget(self.name, 1)
        head.addWidget(_button("Mais", self._more_menu()))
        self.follow, self.music = Switch("Seguir o vídeo"), Switch("Seguir o Spotify")
        self.follow.clicked.connect(lambda on: self._act(ctl.set_follow)(on))
        self.music.clicked.connect(lambda on: self._act(ctl.set_music)(on))

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        colour = QWidget()
        box = QVBoxLayout(colour)
        self.wheel, self.colour = ColorWheel(), QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.wheel.picked.connect(self._act(ctl.pick_colour))
        self.wheel.hovered.connect(self._show_colour)
        box.addWidget(self.wheel, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(self.colour)
        self.whites = WhiteList()
        self.whites.picked.connect(self._act(ctl.pick_white))
        self.tabs.addTab(colour, "Cor")
        self.tabs.addTab(self.whites, "Branco")

        row = QHBoxLayout()
        self.level_label, self.percent = QLabel(), QLabel()
        self.percent.setMinimumWidth(self.fontMetrics().horizontalAdvance("100%"))
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.level = QSlider(Qt.Orientation.Horizontal)
        self.level.setRange(1, 100)
        self.level.setPageStep(10)
        self.level.valueChanged.connect(self._pick_level)
        row.addWidget(self.level_label)
        row.addWidget(self.level, 1)
        row.addWidget(self.percent)
        col.addLayout(head)
        for w in (self.follow, self.music, self.tabs):
            col.addWidget(w)
        col.addLayout(row)
        return panel

    def _more_menu(self):
        ctl, m = self.ctl, QMenu(self)
        self.positions = _choices(m.addMenu("Posição no vídeo"), config.POSITIONS, self._act(ctl.pick_position))
        m.addAction("Piscar para identificar", lambda: ctl.identify())
        m.addSeparator()
        m.addAction("Renomear…", self._rename)
        m.addAction("Mudar cômodo…", self._change_room)
        return m

    def _settings_menu(self):
        ctl, m = self.ctl, QMenu(self)
        self.speeds = _choices(m.addMenu("Reação ao vídeo"), SPEEDS, ctl.set_speed)
        self.brightness = _choices(m.addMenu("Brilho no vídeo"), BRIGHTNESS, ctl.set_brightness_mode)
        sources, self.sources = m.addMenu("Fontes de vídeo"), {}
        for key, label in SOURCE_NAMES.items():
            a = self.sources[key] = sources.addAction(label)
            a.setCheckable(True)
            a.triggered.connect(lambda on, k=key: ctl.set_source(k, on))
        self.dark = m.addAction("Apagar em cenas escuras")
        self.dark.setCheckable(True)
        self.dark.triggered.connect(ctl.set_dark_off)
        m.addSeparator()
        self.search = m.addAction("Procurar lâmpadas na rede", self._do(ctl.search))
        m.addAction("Conta Tuya (chaves das lâmpadas)…", self.on_account)
        self.login = m.addAction("Abrir ao iniciar o sistema")
        self.login.setCheckable(True)
        self.login.triggered.connect(self._autostart)
        m.addSeparator()
        m.addAction("Sair", self.on_quit)
        m.aboutToShow.connect(self._sync_settings)
        return m

    def _sync_settings(self):
        cfg = self.ctl.cfg
        for actions, key in ((self.speeds, "profile"), (self.brightness, "brightness_mode")):
            if cfg[key] in actions:
                actions[cfg[key]].setChecked(True)
        for key, a in self.sources.items():
            a.setChecked(bool(cfg["sources"].get(key)))
        self.dark.setChecked(bool(cfg["dark_off"]))
        self.login.setChecked(autostart.enabled())
        self.search.setEnabled(not self.ctl.searching)
        self.search.setText("Procurando…" if self.ctl.searching else "Procurar lâmpadas na rede")

    # ---------- ações ----------
    def _autostart(self, on):
        try:
            autostart.set_enabled(on)
        except OSError as e:
            self.ctl.view.alert("AmbiLuz", f"Não consegui mudar o início automático: {e}")

    def _pick_level(self, value):
        self.percent.setText(f"{value}%")
        self.ctl.pick_level(value / 100)

    def _show_colour(self, hs):
        hs = hs or self.wheel.mark
        self.colour.setText(colour_name(*hs) if hs else " ")

    def _ask(self, title, label, value, done):
        """Pergunta um texto sem travar as atualizações; vale para a lâmpada escolhida agora."""
        lid, d = self.ctl.selected, QInputDialog(self)
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        d.setWindowTitle(title)
        d.setLabelText(label)
        d.setTextValue(value)

        def accept(text):
            if self.ctl.selected == lid:
                self._act(done)(text)
        d.textValueSelected.connect(accept)
        d.open()

    def _rename(self):
        c = self.ctl.controls()
        self._ask("Renomear", "Nome da lâmpada", c["name"], self.ctl.rename)

    def _change_room(self):
        c = self.ctl.controls()
        self._ask("Mudar cômodo", "Cômodo", c["room"], self.ctl.change_room)

    # ---------- atualização ----------
    def refresh(self):
        if not self.isVisible():
            return
        ctl, cards, c = self.ctl, self.ctl.cards(), self.ctl.controls()
        s = ctl.status()
        looking = ctl.searching and not cards
        self.status.setText("Procurando lâmpadas…" if looking else s.text if cards else "Bem-vindo ao AmbiLuz")
        self.retry.setVisible(ctl.capture_blocked)
        self.scroll.setVisible(bool(cards))
        for w in (self.empty, self.enter, self.look):
            w.setVisible(not cards)
        self.look.setEnabled(not ctl.searching)
        self.all.setVisible(bool(cards))
        self.all.setText("Apagar todas" if ctl.any_on() else "Acender todas")
        self.cards.set_cards(cards)
        if cards:   # até quatro cartões à vista; o resto rola
            one = self.cards.items[cards[0]["id"]].sizeHint().height() + self.cards.column.spacing()
            self.scroll.setFixedHeight(one * min(4, len(cards)))
        self.panel.setVisible(c is not None)
        if c is not None:
            self._show_controls(c)
        if self.count != len(cards):   # apareceram ou sumiram lâmpadas: outra altura
            self.count = len(cards)
            self.layout().activate()
            self.adjustSize()

    def _show_controls(self, c):
        self.name.setText(c["name"])
        self.name.setToolTip(c["name"])
        self.follow.setChecked(c["mode"] == "video")
        self.music.setChecked(c["mode"] == "music")
        self.level_label.setText(LEVEL_LABEL[c["mode"]])
        self.level.setAccessibleName(LEVEL_LABEL[c["mode"]])
        if not self.level.isSliderDown():
            with QSignalBlocker(self.level):
                self.level.setValue(max(1, round(c["level"] * 100)))
            self.percent.setText(f"{self.level.value()}%")
        self.wheel.set_mark(c["colour"])
        if not self.wheel.underMouse():
            self._show_colour(None)
        self.whites.set_kelvin(c["white"])
        self.positions[c["position"]].setChecked(True)
        if self.shown_id != c["id"]:   # outra lâmpada: abre na aba do que ela mostra agora
            self.shown_id = c["id"]
            self.tabs.setCurrentIndex(0 if c["tab"] == "colour" else 1)

    def showEvent(self, event):
        super().showEvent(event)
        self.shown_id = None
        self.ctl.opened()
        self.refresh()

    def closeEvent(self, event):
        """Fechar esconde: o app continua na bandeja. Sem bandeja, fechar é sair."""
        if not self.hides():
            self.on_quit()
        event.accept()
