"""O painel que abre no ícone da bandeja, como o menu do Mac: um cartão por lâmpada e, embaixo,
os controles da lâmpada escolhida. Sem barra de título nem botão na barra de tarefas; clicar
fora ou Esc fecha. Quem o encosta na barra do Plasma é o kwin_popup.js."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QRectF, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QActionGroup, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QInputDialog, QLabel, QLayout, QMenu, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import config
from ..capture import SOURCE_NAMES
from ..labels import BRIGHTNESS, SPEEDS, colour_name
from ..platform.linux import autostart
from .widgets import (PAD, ColorWheel, Level, LightCards, Line, MenuRow, PresetGrid, PushButton, Separator, Switch, Tabs, WhiteList,
                      faded, text_of)

TITLE = "AmbiLuz · Painel"   # o kwin_popup.js reconhece o painel por este título
WIDTH = 332
SHADOW = 16                  # borda transparente onde fica a sombra
RADIUS = 12
LEVEL_LABEL = {"video": "Brilho no vídeo", "music": "Brilho das batidas", "preset": "Brilho do preset", "fixed": "Brilho"}


def style_menu(menu: QMenu):
    """Deixa um menu no mesmo desenho do painel."""
    pal = menu.palette()
    c = {k: v.name(v.NameFormat.HexArgb) for k, v in {
        "bg": pal.color(QPalette.ColorRole.Window), "text": text_of(menu), "line": faded(text_of(menu), 0.15),
        "off": faded(text_of(menu), 0.4),
        "hi": pal.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight),
        "hitext": pal.color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText)}.items()}
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setWindowFlag(Qt.WindowType.FramelessWindowHint)
    menu.setStyleSheet(f"""
        QMenu {{ background: {c['bg']}; border: 1px solid {c['line']}; border-radius: 9px; padding: 5px; }}
        QMenu::item {{ color: {c['text']}; padding: 5px 26px 5px 26px; border-radius: 5px; }}
        QMenu::item:selected {{ background: {c['hi']}; color: {c['hitext']}; }}
        QMenu::item:disabled {{ color: {c['off']}; background: transparent; }}
        QMenu::indicator {{ left: 7px; }}
        QMenu::separator {{ height: 1px; background: {c['line']}; margin: 5px 10px; }}""")
    for a in menu.actions():
        if a.menu():
            style_menu(a.menu())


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


class Panel(QWidget):
    def __init__(self, ctl, on_account, on_quit, hides=lambda: True):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.ctl, self.on_account, self.on_quit, self.hides = ctl, on_account, on_quit, hides
        self.shown_id = None          # lâmpada cujos controles estão na tela
        self.hidden_at = 0.0
        self.hovering = None          # cor sob o mouse na roda
        self.header_text = ""
        self.setWindowTitle(TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.status = Line(0.9, alpha=0.65)
        self.retry = PushButton("Tentar de novo", primary=True)
        self.retry.clicked.connect(self._do(ctl.retry_capture))
        self.cards = LightCards()
        self.cards.selected.connect(self._act(ctl.select))
        self.cards.power.connect(self._act(ctl.toggle_power))
        scroll = self.scroll = QScrollArea()
        scroll.setWidget(self.cards)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for w in (scroll, scroll.viewport(), self.cards):
            w.setAutoFillBackground(False)
        self.empty = QLabel("Nenhuma lâmpada ainda.\n\nTuya, Elgin Smart e Smart Life: entre com a conta do app. "
                            "WiZ: basta procurar na rede.")
        self.empty.setWordWrap(True)
        self.empty.setFixedWidth(WIDTH - 2 * PAD)
        self.enter = PushButton("Entrar com a conta Tuya…", primary=True)
        self.enter.clicked.connect(lambda: on_account())
        self.look = PushButton("Procurar na rede")
        self.look.clicked.connect(self._do(ctl.search))

        col = QVBoxLayout(self)
        col.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)   # o painel acompanha o conteúdo
        col.setContentsMargins(SHADOW, SHADOW + 8, SHADOW, SHADOW + 7)
        col.setSpacing(0)
        strut = QWidget()
        strut.setFixedSize(WIDTH, 0)
        col.addWidget(strut)
        self.retry_box = self._inset(self.retry, top=6)
        self.cards_box = self._inset(scroll, side=12, top=8, bottom=4)
        self.empty_boxes = [self._inset(w, top=4, bottom=4) for w in (self.empty, self.enter, self.look)]
        for w in (self._inset(self.status), self.retry_box, self.cards_box, *self.empty_boxes):
            col.addWidget(w)
        self.lamp = self._lamp()
        col.addWidget(self.lamp)
        col.addWidget(Separator())
        self.all = MenuRow("Apagar todas")
        self.all.clicked.connect(self._do(ctl.toggle_all))
        self.settings = MenuRow("Ajustes", self._settings_menu())
        leave = MenuRow("Sair")
        leave.clicked.connect(lambda: on_quit())
        for w in (self.all, self.settings, leave):
            col.addWidget(w)
        self._style_menus()

    # ---------- montagem ----------
    @staticmethod
    def _inset(widget, side=PAD, top=0, bottom=0):
        """widget com margens; some junto com elas."""
        holder = QWidget()
        box = QHBoxLayout(holder)
        box.setContentsMargins(side, top, side, bottom)
        box.addWidget(widget)
        return holder

    def _act(self, fn):
        """Liga um sinal a uma ação do controlador e redesenha em seguida."""
        def run(*args):
            fn(*args)
            self.refresh()
        return run

    def _do(self, fn):
        """O mesmo, para botões e menus: ignora o "marcado" que o Qt manda junto."""
        return lambda *_: self._act(fn)()

    def _lamp(self):
        ctl, lamp = self.ctl, QWidget()
        col = QVBoxLayout(lamp)
        col.setContentsMargins(0, 4, 0, 0)
        col.setSpacing(0)
        self.header = Line(0.9, QFont.Weight.DemiBold, alpha=0.65)
        self.follow, self.music = Switch("video", "Seguir o vídeo"), Switch("music", "Seguir o Spotify")
        self.follow.clicked.connect(lambda on: self._act(ctl.set_follow)(on))
        self.music.clicked.connect(lambda on: self._act(ctl.set_music)(on))
        self.wheel, self.whites, self.presets = ColorWheel(), WhiteList(), PresetGrid()
        self.wheel.picked.connect(self._act(ctl.pick_colour))
        self.wheel.hovered.connect(self._hover_colour)
        self.whites.picked.connect(self._act(ctl.pick_white))
        self.presets.picked.connect(self._act(ctl.pick_preset))
        self.tabs = Tabs({"Cor": self.wheel, "Branco": self.whites, "Presets": self.presets})
        self.level = Level()
        self.level.valueChanged.connect(lambda v: ctl.pick_level(v / 100))
        self.more = MenuRow("Mais", self._more_menu())
        col.addWidget(Separator())
        col.addWidget(self._inset(self.header))
        for w in (self.follow, self.music, self.tabs, self.level, self.more):
            col.addWidget(w)
        return lamp

    def _menu(self):
        m = QMenu(self)
        m.aboutToHide.connect(self._check_focus)
        return m

    def _more_menu(self):
        ctl, m = self.ctl, self._menu()
        self.positions = _choices(m.addMenu("Posição no vídeo"), config.POSITIONS, self._act(ctl.pick_position))
        m.addAction("Piscar para identificar", lambda: ctl.identify())
        m.addSeparator()
        m.addAction("Renomear…", self._rename)
        m.addAction("Mudar cômodo…", self._change_room)
        return m

    def _settings_menu(self):
        ctl, m = self.ctl, self._menu()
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
        m.addAction("Conta Tuya (chaves das lâmpadas)…", lambda: self.on_account())
        m.addSeparator()
        self.login = m.addAction("Abrir ao iniciar o sistema")
        self.login.setCheckable(True)
        self.login.triggered.connect(self._autostart)
        m.aboutToShow.connect(self._sync_settings)
        return m

    def _style_menus(self):
        for row in (self.more, self.settings):
            style_menu(row.menu)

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

    def _hover_colour(self, hs):
        self.hovering = hs
        self._show_header()

    def _show_header(self):
        """Nome e cômodo da lâmpada; com o mouse na roda, o nome da cor."""
        self.header.setText(colour_name(*self.hovering) if self.hovering else self.header_text)

    def _ask(self, title, label, value, done):
        """Pergunta um texto numa caixa separada; vale para a lâmpada escolhida agora."""
        lid, d = self.ctl.selected, QInputDialog()
        self.dialog = d              # sem pai, o Python precisa guardar a referência
        d.setWindowTitle(title)
        d.setLabelText(label)
        d.setTextValue(value)

        def accept(text):
            if self.ctl.selected == lid:
                self._act(done)(text)
        d.textValueSelected.connect(accept)
        d.show()

    def _rename(self):
        self._ask("Renomear", "Nome da lâmpada", self.ctl.controls()["name"], self.ctl.rename)

    def _change_room(self):
        self._ask("Mudar cômodo", "Cômodo", self.ctl.controls()["room"], self.ctl.change_room)

    # ---------- atualização ----------
    def refresh(self):
        if not self.isVisible():
            return
        ctl, cards, c = self.ctl, self.ctl.cards(), self.ctl.controls()
        looking = ctl.searching and not cards
        self.status.setText("Procurando lâmpadas…" if looking else ctl.status().text if cards
                            else "Bem-vindo ao AmbiLuz")
        self.retry_box.setVisible(ctl.capture_blocked)
        self.cards_box.setVisible(bool(cards))
        for w in self.empty_boxes:
            w.setVisible(not cards)
        self.look.setEnabled(not ctl.searching)
        self.all.setVisible(bool(cards))
        self.all.setText("Apagar todas" if ctl.any_on() else "Acender todas")
        self.cards.set_cards(cards)
        tall = self.screen().availableGeometry().height() > 900
        self.scroll.setFixedHeight(self.cards.height_for(3 if tall else 2))   # o resto rola
        self.lamp.setVisible(c is not None)
        if c is not None:
            self._show_controls(c)

    def _show_controls(self, c):
        self.header_text = c["name"] + (f" · {c['room']}" if c["room"] else "")
        self._show_header()
        self.follow.setChecked(c["mode"] == "video")
        self.music.setChecked(c["mode"] == "music")
        self.level.setAccessibleName(LEVEL_LABEL[c["mode"]])
        self.level.setToolTip(f"{LEVEL_LABEL[c['mode']]}: {max(1, round(c['level'] * 100))}%")
        if not self.level.isSliderDown():
            with QSignalBlocker(self.level):
                self.level.setValue(max(1, round(c["level"] * 100)))
            self.level.update()
        self.wheel.set_mark(c["colour"])
        self.whites.set_kelvin(c["white"])
        self.presets.set_preset(c["preset"])
        self.positions[c["position"]].setChecked(True)
        if self.shown_id != c["id"]:   # outra lâmpada: abre na aba do que ela mostra agora
            self.shown_id = c["id"]
            self.tabs.setCurrentIndex(("colour", "white", "preset").index(c["tab"]))

    # ---------- abrir e fechar ----------
    def just_hidden(self) -> bool:
        """Fechou agora mesmo: o clique no ícone que tirou o foco não deve abrir de novo."""
        return time.monotonic() - self.hidden_at < 0.4

    def _check_focus(self):
        QTimer.singleShot(120, self._hide_if_left)

    def _hide_if_left(self):
        """Fecha se o usuário clicou fora. Um submenu do painel aberto não conta como fora."""
        if self.isVisible() and self.hides() and not self.isActiveWindow() and not QApplication.activePopupWidget():
            self.hide()

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate:
            self._check_focus()
        elif event.type() == QEvent.Type.PaletteChange and hasattr(self, "settings"):
            self._style_menus()
        return super().event(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.shown_id = self.hovering = None
        self.ctl.opened()
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.hidden_at = time.monotonic()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.hides():
            self.hide()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):   # clique na sombra é clique fora
        if self.hides() and not self._body().contains(event.position()):
            self.hide()

    def closeEvent(self, event):
        """Fechar só esconde. Sem bandeja não haveria como voltar: aí é sair."""
        if not self.hides():
            self.on_quit()
        event.accept()

    def _body(self) -> QRectF:
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def paintEvent(self, event):
        p, body = QPainter(self), self._body()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(SHADOW, 0, -1):   # camadas finas somadas: sombra suave, mais forte embaixo
            p.setBrush(faded(Qt.GlobalColor.black, 0.022))
            p.drawRoundedRect(body.adjusted(-i, -i + 4, i, min(i + 2, SHADOW)), RADIUS + i, RADIUS + i)
        p.setPen(QPen(faded(text_of(self), 0.18), 1))
        p.setBrush(self.palette().color(QPalette.ColorRole.Window))
        p.drawRoundedRect(body.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
