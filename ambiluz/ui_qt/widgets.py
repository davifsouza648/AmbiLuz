"""Peças do painel, no desenho do menu do Mac: cartões das lâmpadas, chaves, seletor de abas,
roda de cores, lista de brancos, presets, brilho e linhas de menu.

As cores vêm sempre da paleta do sistema, para acompanhar o tema claro ou escuro do Plasma."""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QGridLayout, QHBoxLayout, QSizePolicy, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import wheel
from ..labels import WHITES
from ..presets import PRESETS

PAD = 16        # margem lateral do conteúdo
PANE_H = 172    # altura da roda de cores e da lista de brancos
WHITE = QColor(255, 255, 255)
SLIDE_Y, FLIP_X = 2, 4   # xdg_positioner: o que o KWin pode fazer se o menu não couber


def qcolor(rgb, alpha=1.0) -> QColor:
    return QColor.fromRgbF(*(min(1.0, max(0.0, float(c))) for c in rgb), alpha)


def faded(color, alpha: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(alpha)
    return c


def text_of(w: QWidget) -> QColor:
    return w.palette().color(QPalette.ColorRole.WindowText)


def accent_of(w: QWidget) -> QColor:
    return w.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight)


def font_of(w: QWidget, scale=1.0, weight=QFont.Weight.Normal) -> QFont:
    f = QFont(w.font())
    f.setPointSizeF(max(7.0, f.pointSizeF() * scale))
    f.setWeight(weight)
    return f


def painter(w) -> QPainter:
    p = QPainter(w)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return p


def write(p, rect, text, font, color, align=Qt.AlignmentFlag.AlignLeft):
    """Uma linha de texto em rect, com reticências se não couber."""
    p.setFont(font)
    p.setPen(color)
    p.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter,
               p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width())))


def draw_bulb(p: QPainter, r: QRectF, color: QColor, outline: QColor | None = None):
    """Uma lâmpada cabendo em r."""
    d = min(r.width(), r.height())
    x, y = r.center().x(), r.top() + (r.height() - d) / 2
    glass, base = QPainterPath(), QPainterPath()
    glass.addEllipse(QRectF(x - d * 0.33, y + d * 0.04, d * 0.66, d * 0.66))
    base.addRoundedRect(QRectF(x - d * 0.17, y + d * 0.55, d * 0.34, d * 0.23), d * 0.04, d * 0.04)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(outline, max(1.0, d * 0.05)) if outline else Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(glass.united(base))
    p.drawRoundedRect(QRectF(x - d * 0.13, y + d * 0.84, d * 0.26, d * 0.10), d * 0.05, d * 0.05)
    p.restore()


def draw_icon(p: QPainter, name: str, c: QPointF, color: QColor, size=16.0):
    """Ícones de traço, num quadrado de lado size em volta de c."""
    p.save()
    p.translate(c)
    p.scale(size / 16, size / 16)
    p.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if name == "power":
        p.drawArc(QRectF(-5, -4.5, 10, 10), 125 * 16, 290 * 16)
        p.drawLine(QPointF(0, -6.5), QPointF(0, -0.5))
    elif name == "video":
        p.drawRoundedRect(QRectF(-7.5, -6, 15, 10.5), 2, 2)
        p.drawLine(QPointF(-3, 7), QPointF(3, 7))
        p.setBrush(color)
        p.drawPolygon([QPointF(-1.5, -3), QPointF(-1.5, 1.5), QPointF(2.2, -0.75)])
    elif name == "music":
        p.drawLine(QPointF(-3, 4.5), QPointF(-3, -5.5))
        p.drawLine(QPointF(5, 3), QPointF(5, -7))
        p.drawLine(QPointF(-3, -5.5), QPointF(5, -7))
        p.setBrush(color)
        p.drawEllipse(QPointF(-4.7, 4.7), 1.8, 1.5)
        p.drawEllipse(QPointF(3.3, 3.2), 1.8, 1.5)
    elif name in ("sun-small", "sun"):
        big = name == "sun"
        if big:
            p.setBrush(color)
        r0 = 3.2 if big else 2.4
        p.drawEllipse(QPointF(0, 0), r0, r0)
        for k in range(8):
            p.save()
            p.rotate(45 * k)
            p.drawLine(QPointF(0, -r0 - 2.2), QPointF(0, -r0 - (4 if big else 2.6)))
            p.restore()
    elif name == "check":
        p.setPen(QPen(color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([QPointF(-4.5, 0.5), QPointF(-1.5, 3.5), QPointF(4.5, -3.5)])
    elif name == "chevron":
        p.drawPolyline([QPointF(-1.5, -3.5), QPointF(2, 0), QPointF(-1.5, 3.5)])
    p.restore()


class Line(QWidget):
    """Texto de uma linha (título ou estado) que nunca alarga o painel."""

    def __init__(self, scale=1.0, weight=QFont.Weight.Normal, alpha=1.0, parent=None):
        super().__init__(parent)
        self.scale, self.weight, self.alpha, self.value = scale, weight, alpha, ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def text(self) -> str:
        return self.value

    def setText(self, value: str):
        if value != self.value:
            self.value = value
            self.setAccessibleName(value)
            self.setToolTip(value)
            self.update()

    def sizeHint(self):
        return QSize(40, self.fontMetrics().height() + 4)

    def paintEvent(self, event):
        p = painter(self)
        write(p, QRectF(self.rect()), self.value, font_of(self, self.scale, self.weight),
              faded(text_of(self), self.alpha))


class Separator(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(9)

    def paintEvent(self, event):
        QPainter(self).fillRect(PAD, 4, self.width() - 2 * PAD, 1, faded(text_of(self), 0.12))


# ---------- cartões das lâmpadas ----------
class PowerButton(QAbstractButton):
    SIZE = 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE + 6, self.SIZE + 6)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.on = True

    def paintEvent(self, event):
        p, text = painter(self), text_of(self)
        c, r = QPointF(self.width() / 2, self.height() / 2), self.SIZE / 2
        fill = accent_of(self) if self.on else faded(text, 0.12)
        if self.underMouse() or self.isDown():
            fill = fill.lighter(112) if self.on else faded(text, 0.2)
        p.setPen(QPen(faded(text, 0.6), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawEllipse(c, r, r)
        draw_icon(p, "power", c + QPointF(0, 0.5), WHITE if self.on else faded(text, 0.6), 14)


class LightCard(QAbstractButton):
    """Uma lâmpada: ícone na cor atual, nome, cômodo, o que está fazendo e o botão de ligar."""
    power = Signal(str)

    def __init__(self, lid, parent=None):
        super().__init__(parent)
        self.lid, self.card = lid, {}
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.button = PowerButton(self)
        self.button.clicked.connect(lambda: self.power.emit(self.lid))

    def _lines(self):
        """[(altura, fonte)] do nome, do cômodo e do estado."""
        from PySide6.QtGui import QFontMetrics
        fonts = font_of(self, 1.0, QFont.Weight.DemiBold), font_of(self, 0.88), font_of(self, 0.85)
        return [(QFontMetrics(f).height(), f) for f in fonts]

    def sizeHint(self):
        return QSize(130, 52 + sum(h for h, _ in self._lines()) + 10)

    def resizeEvent(self, event):
        self.button.move(self.width() - self.button.width() - 7, 7)

    def show_card(self, card):
        self.setChecked(card["selected"])
        if card == self.card:
            return
        self.card = card
        self.button.on = card["on"]
        self.button.setAccessibleName(f"{'Apagar' if card['on'] else 'Acender'} {card['name']}")
        self.button.setToolTip("Apagar" if card["on"] else "Acender")
        self.setAccessibleName(f"{card['name']}, {card['room']}, {card['status']}")
        self.setToolTip(f"{card['name']}\n{card['status']}")
        self.update()
        self.button.update()

    def nextCheckState(self):   # clicar escolhe; quem desmarca é a escolha de outra
        self.setChecked(True)

    def paintEvent(self, event):
        if not self.card:
            return
        p, c, text, accent = painter(self), self.card, text_of(self), accent_of(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            p.setPen(QPen(accent, 1.5))
            p.setBrush(faded(accent, 0.16))
        else:
            p.setPen(QPen(faded(text, 0.5), 1) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.setBrush(faded(text, 0.10 if self.underMouse() else 0.055))
        p.drawRoundedRect(r, 12, 12)
        icon = QRectF(9, 7, 40, 40)
        if c["on"]:
            colour = qcolor(c["rgb"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(faded(colour, 0.28))
            p.drawEllipse(icon.adjusted(1, 1, -1, -1))
            draw_bulb(p, icon.adjusted(8, 8, -8, -8), colour, faded(text, 0.22))
        else:
            draw_bulb(p, icon.adjusted(8, 8, -8, -8), Qt.GlobalColor.transparent, faded(text, 0.35))
        y = 51.0
        for (h, font), value, alpha in zip(self._lines(), (c["name"], c["room"] or "Sem cômodo", c["status"]),
                                           (1.0, 0.7, 0.55)):
            write(p, QRectF(12, y, self.width() - 22, h), value, font, faded(text, alpha))
            y += h


class LightCards(QWidget):
    selected = Signal(str)
    power = Signal(str)
    COLS = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: dict[str, LightCard] = {}
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        for col in range(self.COLS):
            self.grid.setColumnStretch(col, 1)

    def height_for(self, rows) -> int:
        """Altura de até rows linhas de cartões."""
        rows = min(rows, (len(self.items) + self.COLS - 1) // self.COLS)
        one = next(iter(self.items.values())).sizeHint().height() if self.items else 0
        return rows * (one + self.grid.spacing()) - self.grid.spacing() if rows else 0

    def set_cards(self, cards):
        if [c["id"] for c in cards] != list(self.items):
            for w in self.items.values():
                self.grid.removeWidget(w)
                w.deleteLater()
            self.items = {}
            for i, c in enumerate(cards):
                w = self.items[c["id"]] = LightCard(c["id"], self)
                w.clicked.connect(lambda _=False, lid=c["id"]: self.selected.emit(lid))
                w.power.connect(self.power)
                # uma lâmpada sozinha (ou a última de um número ímpar) ocupa meia largura, como no Mac
                self.grid.addWidget(w, i // self.COLS, i % self.COLS)
        for c in cards:
            self.items[c["id"]].show_card(c)


# ---------- chaves, abas e linhas ----------
class Switch(QCheckBox):
    """Ícone e texto à esquerda, chave à direita."""

    def __init__(self, icon, text, parent=None):
        super().__init__(text, parent)
        self.icon_name = icon
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(200, max(32, self.fontMetrics().height() + 12))

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p, text, accent, mid = painter(self), text_of(self), accent_of(self), self.height() / 2
        draw_icon(p, self.icon_name, QPointF(PAD + 8, mid), faded(text, 0.7))
        write(p, QRectF(PAD + 26, 0, self.width() - 2 * PAD - 70, self.height()), self.text(), self.font(), text)
        track = QRectF(self.width() - PAD - 36, mid - 10, 36, 20)
        p.setPen(QPen(faded(text, 0.6), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(accent if self.isChecked() else faded(text, 0.2))
        p.drawRoundedRect(track, 10, 10)
        p.setPen(QPen(QColor(0, 0, 0, 40), 0.5))
        p.setBrush(WHITE)
        p.drawEllipse(QPointF(track.right() - 10 if self.isChecked() else track.left() + 10, mid), 8, 8)


class Segment(QAbstractButton):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(80, self.fontMetrics().height() + 8)

    def paintEvent(self, event):
        p, text = painter(self), text_of(self)
        if self.isChecked():
            dark = self.palette().window().color().lightness() < 128
            p.setPen(QPen(faded(text, 0.6), 1) if self.hasFocus() else QPen(QColor(0, 0, 0, 35), 0.5))
            p.setBrush(faded(text, 0.22) if dark else WHITE)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        write(p, QRectF(self.rect()), self.text(),
              font_of(self, 0.95, QFont.Weight.Medium if self.isChecked() else QFont.Weight.Normal),
              text if self.isChecked() else faded(text, 0.75), Qt.AlignmentFlag.AlignHCenter)


class Groove(QWidget):
    """O fundo do seletor de abas."""

    def paintEvent(self, event):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(faded(text_of(self), 0.09))
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)


class Tabs(QWidget):
    """Seletor de partes iguais em cima, e o conteúdo da parte escolhida embaixo."""

    def __init__(self, pages: dict, parent=None):
        super().__init__(parent)
        self.group, self.stack = QButtonGroup(self), QStackedWidget()
        bar = Groove()
        row = QHBoxLayout(bar)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(0)
        for i, (label, page) in enumerate(pages.items()):
            b = Segment(label)
            self.group.addButton(b, i)
            row.addWidget(b)
            self.stack.addWidget(page)
        self.stack.setFixedHeight(PANE_H)
        self.group.idClicked.connect(self.stack.setCurrentIndex)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 6, 0, 0)
        col.setSpacing(6)
        holder = QHBoxLayout()
        holder.setContentsMargins(PAD, 0, PAD, 0)
        holder.addWidget(bar)
        col.addLayout(holder)
        col.addWidget(self.stack)
        self.setCurrentIndex(0)

    def setCurrentIndex(self, i):
        self.group.button(i).setChecked(True)
        self.stack.setCurrentIndex(i)

    def currentIndex(self):
        return self.stack.currentIndex()


class MenuRow(QAbstractButton):
    """Uma linha de menu. Com menu, abre o submenu ao lado."""

    def __init__(self, text, menu=None, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.menu = menu
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        if menu:
            self.clicked.connect(self._open)
            menu.aboutToHide.connect(self.update)

    def _open(self):
        # No Wayland o app não sabe onde está na tela. Diz só "ao lado desta linha", e o KWin abre à
        # direita ou, sem espaço (a bandeja fica no canto), à esquerda
        self.menu.winId()   # cria a janela do menu, para receber as propriedades
        window, edge = self.menu.windowHandle(), Qt.Edge
        beside = QRect(self.mapTo(self.window(), QPoint(4, -6)), QSize(self.width() - 8, self.height()))
        for name, value in {"AnchorRect": beside, "Anchor": edge.TopEdge | edge.RightEdge,
                            "Gravity": edge.BottomEdge | edge.RightEdge, "ConstraintAdjustment": FLIP_X | SLIDE_Y}.items():
            window.setProperty(f"_q_waylandPopup{name}", value)
        self.menu.popup(self.mapToGlobal(self.rect().topRight()))

    def sizeHint(self):
        return QSize(200, self.fontMetrics().height() + 10)

    def paintEvent(self, event):
        p, text = painter(self), text_of(self)
        if self.underMouse() or self.hasFocus() or self.menu and self.menu.isVisible():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent_of(self))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(6, 0, -6, 0), 6, 6)
            text = self.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText)
        write(p, QRectF(PAD, 0, self.width() - 2 * PAD - 16, self.height()), self.text(), self.font(), text)
        if self.menu:
            draw_icon(p, "chevron", QPointF(self.width() - PAD - 4, self.height() / 2), faded(text, 0.7), 14)


class PushButton(QAbstractButton):
    """Botão cheio do painel vazio (primary: o principal)."""

    def __init__(self, text, primary=False, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.primary = primary
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 28, self.fontMetrics().height() + 14)

    def paintEvent(self, event):
        p, text = painter(self), text_of(self)
        fill = accent_of(self) if self.primary else faded(text, 0.1)
        if self.underMouse() and self.isEnabled():
            fill = fill.lighter(110) if self.primary else faded(text, 0.16)
        p.setPen(QPen(faded(text, 0.6), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        write(p, QRectF(self.rect()), self.text(), font_of(self, 1.0, QFont.Weight.Medium),
              faded(WHITE if self.primary else text, 1.0 if self.isEnabled() else 0.5), Qt.AlignmentFlag.AlignHCenter)


# ---------- cor, branco e brilho ----------
class ColorWheel(QWidget):
    """Clicar ou arrastar escolhe matiz (0..360, cor da tela) e saturação. As setas também."""
    picked = Signal(float, float)
    hovered = Signal(object)     # (h, s) sob o mouse, ou None
    SIZE = 156

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName("Roda de cores")
        self.mark, self.dragging, self.image = None, False, None

    def set_mark(self, hs):
        if hs != self.mark and not self.dragging:
            self.mark = hs
            self.update()

    def _center(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2)

    def _at(self, event, clamp=False):
        d = event.position() - self._center()
        return wheel.pick(d.x(), d.y(), self.SIZE / 2, clamp)

    def _pick(self, hs):
        self.mark = (round(hs[0], 1), round(hs[1], 3))
        self.update()
        self.picked.emit(*self.mark)
        self.hovered.emit(self.mark)

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        n = round(self.SIZE * ratio)
        if self.image is None or self.image.width() != n:
            px = wheel.pixels(n)
            self.image = QImage(px.tobytes(), n, n, n * 4, QImage.Format.Format_RGBA8888_Premultiplied).copy()
        p, c, radius, text = painter(self), self._center(), self.SIZE / 2, text_of(self)
        p.drawImage(QRectF(c.x() - radius, c.y() - radius, self.SIZE, self.SIZE), self.image)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(accent_of(self), 2) if self.hasFocus() else QPen(faded(text, 0.15), 0.8))
        p.drawEllipse(c, radius, radius)
        if self.mark:
            h, s = self.mark
            at = c + QPointF(*wheel.place(h, s, radius))
            p.setPen(QPen(WHITE, 3))
            p.setBrush(QColor.fromHsvF(h % 360 / 360, s, 1.0))
            p.drawEllipse(at, 8, 8)
            p.setPen(QPen(QColor(0, 0, 0, 90), 0.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(at, 9.5, 9.5)

    def mousePressEvent(self, event):
        hs = self._at(event) if event.button() == Qt.MouseButton.LeftButton else None
        self.dragging = hs is not None
        if hs:
            self._pick(hs)

    def mouseMoveEvent(self, event):
        if self.dragging:
            self._pick(self._at(event, clamp=True))
        else:
            self.hovered.emit(self._at(event))

    def mouseReleaseEvent(self, event):
        self.dragging = False

    def leaveEvent(self, event):
        self.hovered.emit(None)

    def keyPressEvent(self, event):
        steps = {Qt.Key.Key_Left: (5, 0), Qt.Key.Key_Right: (-5, 0), Qt.Key.Key_Up: (0, 0.05),
                 Qt.Key.Key_Down: (0, -0.05)}
        if event.key() not in steps:
            super().keyPressEvent(event)
            return
        (h, s), (dh, ds) = self.mark or (0.0, 1.0), steps[event.key()]
        self._pick(((h + dh) % 360, min(1.0, max(0.0, s + ds))))


class WhiteRow(QAbstractButton):
    def __init__(self, name, kelvin, rgb, parent=None):
        super().__init__(parent)
        self.kelvin, self.rgb = kelvin, rgb
        self.setText(name)
        self.setAccessibleName(f"{name}, {kelvin} K")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def nextCheckState(self):
        self.setChecked(True)

    def paintEvent(self, event):
        p, text, accent, mid = painter(self), text_of(self), accent_of(self), self.height() / 2
        if self.isChecked() or self.underMouse() or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(faded(accent, 0.2) if self.isChecked() else faded(text, 0.07))
            p.drawRoundedRect(QRectF(PAD - 8, 2, self.width() - 2 * PAD + 16, self.height() - 4), 7, 7)
        p.setPen(QPen(faded(text, 0.25), 0.8))
        p.setBrush(qcolor(self.rgb))
        p.drawEllipse(QPointF(PAD + 9, mid), 9, 9)
        right = self.width() - PAD - (24 if self.isChecked() else 0)
        write(p, QRectF(PAD + 28, 0, right - PAD - 90, self.height()), self.text(), self.font(), text)
        write(p, QRectF(right - 60, 0, 60, self.height()), f"{self.kelvin} K", font_of(self, 0.88),
              faded(text, 0.65), Qt.AlignmentFlag.AlignRight)
        if self.isChecked():
            draw_icon(p, "check", QPointF(self.width() - PAD - 7, mid), accent)


class WhiteList(QWidget):
    picked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = {k: WhiteRow(name, k, rgb) for name, k, rgb in WHITES}
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 4, 0, 4)
        col.setSpacing(0)
        for k, row in self.rows.items():
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            row.clicked.connect(lambda _=False, k=k: self.picked.emit(k))
            col.addWidget(row)

    def set_kelvin(self, kelvin):
        for k, row in self.rows.items():
            row.setChecked(k == kelvin)


class PresetTile(QAbstractButton):
    """Um preset: as cores dele num degradê, que anda enquanto o preset está ligado."""

    def __init__(self, key, preset, parent=None):
        super().__init__(parent)
        self.key, self.preset = key, preset
        self.setText(preset.name)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def nextCheckState(self):
        pass   # quem marca é o estado da lâmpada: clicar no que está ligado desliga

    def paintEvent(self, event):
        p, r, stops = painter(self), QRectF(self.rect()).adjusted(2, 2, -2, -2), self.preset.stops
        g = QLinearGradient(r.topLeft(), r.topRight())
        cycle = self.preset.step * len(stops)
        start = time.monotonic() / cycle % 1.0 if self.isChecked() else 0.0
        for i in range(9):
            pos = (start + i / 8 * 0.7) % 1.0 * len(stops)
            (h0, s0, v0), (h1, s1, v1) = stops[int(pos) % len(stops)], stops[(int(pos) + 1) % len(stops)]
            f = pos % 1.0
            h = (h0 + ((h1 - h0 + 180) % 360 - 180) * f) % 360
            g.setColorAt(i / 8, QColor.fromHsvF(h / 360, s0 + (s1 - s0) * f, 0.35 + 0.6 * (v0 + (v1 - v0) * f)))
        if self.isChecked() or self.hasFocus():
            p.setPen(QPen(text_of(self), 2))
        else:
            p.setPen(QPen(faded(text_of(self), 0.5 if self.underMouse() else 0.12), 1))
        p.setBrush(g)
        p.drawRoundedRect(r, 9, 9)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 50 if self.underMouse() else 75))   # o nome se lê sobre qualquer cor
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 8, 8)
        font = font_of(self, 0.88, QFont.Weight.DemiBold)
        write(p, r.adjusted(4, 1, -4, 1), self.text(), font, QColor(0, 0, 0, 150), Qt.AlignmentFlag.AlignHCenter)
        write(p, r.adjusted(4, 0, -4, 0), self.text(), font, WHITE, Qt.AlignmentFlag.AlignHCenter)


class PresetGrid(QWidget):
    picked = Signal(str)
    COLS = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tiles = {key: PresetTile(key, preset) for key, preset in PRESETS.items()}
        grid = QGridLayout(self)
        grid.setContentsMargins(PAD - 2, 2, PAD - 2, 0)
        grid.setSpacing(3)
        for i, (key, tile) in enumerate(self.tiles.items()):
            tile.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            grid.addWidget(tile, i // self.COLS, i % self.COLS)
        self.timer = QTimer(self, interval=60, timeout=self._move)

    def set_preset(self, key):
        for k, tile in self.tiles.items():
            tile.setChecked(k == key)
        self._run()

    def _move(self):
        for tile in self.tiles.values():
            if tile.isChecked():
                tile.update()

    def _run(self):
        """O degradê só anda com a aba à vista e um preset ligado."""
        on = self.isVisible() and any(t.isChecked() for t in self.tiles.values())
        if on != self.timer.isActive():
            self.timer.start() if on else self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._run()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._run()


class Level(QSlider):
    """Sol pequeno ─────●──── sol grande, de 1 a 100."""
    KNOB, EDGE = 9, PAD + 24

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(1, 100)
        self.setPageStep(10)
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _span(self):
        return self.EDGE + self.KNOB, self.width() - self.EDGE - self.KNOB

    def _value_at(self, x) -> int:
        a, b = self._span()
        return round(1 + 99 * min(1.0, max(0.0, (x - a) / (b - a))))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._value_at(event.position().x()))

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))

    def mouseReleaseEvent(self, event):
        self.setSliderDown(False)

    def paintEvent(self, event):
        p, text, mid = painter(self), text_of(self), self.height() / 2
        (a, b), k = self._span(), self.KNOB
        x = a + (b - a) * (self.value() - 1) / 99
        draw_icon(p, "sun-small", QPointF(PAD + 8, mid), faded(text, 0.7))
        draw_icon(p, "sun", QPointF(self.width() - PAD - 8, mid), faded(text, 0.7))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(faded(text, 0.16))
        p.drawRoundedRect(QRectF(a - k, mid - 2, b - a + 2 * k, 4), 2, 2)
        p.setBrush(accent_of(self))
        p.drawRoundedRect(QRectF(a - k, mid - 2, x - a + k, 4), 2, 2)
        p.setPen(QPen(accent_of(self), 2) if self.hasFocus() else QPen(QColor(0, 0, 0, 60), 0.8))
        p.setBrush(WHITE)
        p.drawEllipse(QPointF(x, mid), k, k)
