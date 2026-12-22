"""Peças da janela: cartões das lâmpadas, chave, roda de cores e lista de brancos.

As cores vêm sempre da paleta do sistema, para acompanhar o tema claro ou escuro do Plasma."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import wheel
from ..labels import WHITES


def qcolor(rgb, alpha=1.0) -> QColor:
    return QColor.fromRgbF(*(min(1.0, max(0.0, float(c))) for c in rgb), alpha)


def faded(color: QColor, alpha: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(alpha)
    return c


def draw_bulb(p: QPainter, r: QRectF, color: QColor, outline: QColor | None = None):
    """Uma lâmpada cabendo em r."""
    d = min(r.width(), r.height())
    x, y = r.center().x(), r.top() + (r.height() - d) / 2
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(outline, max(1.0, d * 0.05)) if outline else Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(QRectF(x - d * 0.33, y + d * 0.04, d * 0.66, d * 0.66))
    p.drawRoundedRect(QRectF(x - d * 0.16, y + d * 0.62, d * 0.32, d * 0.16), d * 0.03, d * 0.03)
    p.drawRoundedRect(QRectF(x - d * 0.13, y + d * 0.83, d * 0.26, d * 0.10), d * 0.05, d * 0.05)
    p.restore()


class Elided(QLabel):
    """Texto de uma linha que termina em reticências em vez de alargar a janela."""

    def minimumSizeHint(self):
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(self.palette().windowText().color())
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width()))


class PowerButton(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.on = True

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = self.palette().text().color()
        if self.underMouse() or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(faded(text, 0.12))
            p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))
        p.setPen(QPen(faded(text, 0.95 if self.on else 0.4), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(10, 10, 14, 14), 125 * 16, 290 * 16)
        p.drawLine(QPointF(17, 8), QPointF(17, 16))


class LightCard(QAbstractButton):
    """Uma lâmpada: cor atual, nome, cômodo, o que está fazendo e o botão de ligar."""
    power = Signal(str)

    def __init__(self, lid, parent=None):
        super().__init__(parent)
        self.lid, self.card = lid, {}
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.button = PowerButton(self)
        self.button.clicked.connect(lambda: self.power.emit(self.lid))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 10, 0)
        row.addStretch()
        row.addWidget(self.button)

    def sizeHint(self):
        return QSize(320, max(56, self.fontMetrics().height() * 2 + 20))

    def show_card(self, card):
        self.setChecked(card["selected"])
        if card == self.card:
            return
        self.card = card
        self.button.on = card["on"]
        self.button.setAccessibleName(f"{'Apagar' if card['on'] else 'Acender'} {card['name']}")
        self.button.setToolTip("Apagar" if card["on"] else "Acender")
        self.setAccessibleName(f"{card['name']}, {card['room']}, {card['status']}")
        self.update()
        self.button.update()

    def nextCheckState(self):   # clicar escolhe; quem desmarca é a escolha de outra
        self.setChecked(True)

    def paintEvent(self, event):
        if not self.card:
            return
        p, pal, c = QPainter(self), self.palette(), self.card
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        text, accent = pal.text().color(), pal.highlight().color()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(accent, 1.5) if self.isChecked() or self.hasFocus() else QPen(faded(text, 0.12), 1))
        p.setBrush(faded(accent, 0.14) if self.isChecked() else faded(text, 0.08 if self.underMouse() else 0.04))
        p.drawRoundedRect(r, 10, 10)
        draw_bulb(p, QRectF(12, (self.height() - 32) / 2, 32, 32),
                  qcolor(c["rgb"]) if c["on"] else faded(text, 0.18), faded(text, 0.25))
        width, line = self.width() - 54 - 52, self.fontMetrics().height()
        top = (self.height() - 2 * line - 2) / 2
        name, room = c["name"], f"  {c['room']}" if c["room"] else ""
        bold = self.font()
        bold.setBold(True)
        p.setFont(bold)
        p.setPen(text)
        name = p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, width)
        used = p.fontMetrics().horizontalAdvance(name)
        p.drawText(QRectF(54, top, width, line), Qt.AlignmentFlag.AlignVCenter, name)
        p.setFont(self.font())
        p.setPen(faded(text, 0.7))
        p.drawText(QRectF(54 + used, top, max(0, width - used), line), Qt.AlignmentFlag.AlignVCenter,
                   self.fontMetrics().elidedText(room, Qt.TextElideMode.ElideRight, max(0, width - used)))
        p.drawText(QRectF(54, top + line + 2, width, line), Qt.AlignmentFlag.AlignVCenter,
                   self.fontMetrics().elidedText(c["status"], Qt.TextElideMode.ElideRight, width))


class LightCards(QWidget):
    selected = Signal(str)
    power = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: dict[str, LightCard] = {}
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(6)

    def set_cards(self, cards):
        if [c["id"] for c in cards] != list(self.items):
            for w in self.items.values():
                self.column.removeWidget(w)
                w.deleteLater()
            self.items = {}
            for c in cards:
                w = self.items[c["id"]] = LightCard(c["id"], self)
                w.clicked.connect(lambda _=False, lid=c["id"]: self.selected.emit(lid))
                w.power.connect(self.power)
                self.column.addWidget(w)
        for c in cards:
            self.items[c["id"]].show_card(c)


class Switch(QCheckBox):
    """QCheckBox desenhado como chave, com o texto à esquerda."""

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 60, max(30, self.fontMetrics().height() + 8))

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p, pal = QPainter(self), self.palette()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        text, accent = pal.windowText().color(), pal.highlight().color()
        p.setPen(text)
        p.drawText(self.rect().adjusted(2, 0, -50, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        track = QRectF(self.width() - 40, (self.height() - 20) / 2, 38, 20)
        p.setPen(QPen(accent if self.isChecked() or self.hasFocus() else faded(text, 0.35), 1))
        p.setBrush(accent if self.isChecked() else faded(text, 0.12))
        p.drawRoundedRect(track, 10, 10)
        x = track.right() - 18 if self.isChecked() else track.left() + 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pal.highlightedText().color() if self.isChecked() else faded(text, 0.75))
        p.drawEllipse(QRectF(x, track.top() + 2, 16, 16))


class ColorWheel(QWidget):
    """Clicar ou arrastar escolhe matiz (0..360, cor da tela) e saturação. As setas também."""
    picked = Signal(float, float)
    hovered = Signal(object)     # (h, s) sob o mouse, ou None
    SIZE = 176

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(self.SIZE + 20, self.SIZE + 20)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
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

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        n = round(self.SIZE * ratio)
        if self.image is None or self.image.width() != n:
            px = wheel.pixels(n)
            self.image = QImage(px.tobytes(), n, n, n * 4, QImage.Format.Format_RGBA8888_Premultiplied).copy()
        p, c, radius = QPainter(self), self._center(), self.SIZE / 2
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(c.x() - radius, c.y() - radius, self.SIZE, self.SIZE), self.image)
        p.setBrush(Qt.BrushStyle.NoBrush)
        text = self.palette().windowText().color()
        p.setPen(QPen(faded(self.palette().highlight().color(), 0.9) if self.hasFocus() else faded(text, 0.2),
                      2 if self.hasFocus() else 1))
        p.drawEllipse(c, radius, radius)
        if self.mark:
            h, s = self.mark
            at = c + QPointF(*wheel.place(h, s, radius))
            p.setPen(QPen(QColor(0, 0, 0, 90), 1))
            p.drawEllipse(at, 10, 10)
            p.setPen(QPen(Qt.GlobalColor.white, 3))
            p.setBrush(QColor.fromHsvF(h % 360 / 360, s, 1.0))
            p.drawEllipse(at, 8, 8)

    def mousePressEvent(self, event):
        hs = self._at(event) if event.button() == Qt.MouseButton.LeftButton else None
        self.dragging = hs is not None
        if hs:
            self._pick(hs)

    def mouseMoveEvent(self, event):
        if self.dragging:
            self._pick(self._at(event, clamp=True))
        self.hovered.emit(self.mark if self.dragging else self._at(event))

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


class WhiteList(QListWidget):
    picked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(self.Shape.NoFrame)
        self.setAccessibleName("Luz branca")
        self.viewport().setAutoFillBackground(False)
        self.setIconSize(QSize(20, 20))
        for name, kelvin, rgb in WHITES:
            item = QListWidgetItem(f"{name}  ·  {kelvin} K")
            item.setData(Qt.ItemDataRole.UserRole, kelvin)
            item.setSizeHint(QSize(0, 34))
            item.setIcon(self._swatch(rgb))
            self.addItem(item)
        self.itemClicked.connect(self._pick)
        self.itemActivated.connect(self._pick)

    def _pick(self, item):
        self.picked.emit(item.data(Qt.ItemDataRole.UserRole))

    @staticmethod
    def _swatch(rgb):
        from PySide6.QtGui import QIcon, QPixmap
        pm = QPixmap(40, 40)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(0, 0, 0, 70), 2))
        p.setBrush(qcolor(rgb))
        p.drawEllipse(2, 2, 36, 36)
        p.end()
        icon = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
            icon.addPixmap(pm, mode)
        return icon

    def set_kelvin(self, kelvin):
        for i in range(self.count()):
            if self.item(i).data(Qt.ItemDataRole.UserRole) == kelvin:
                if self.currentRow() != i:
                    self.setCurrentRow(i)
                return
        if self.currentRow() != -1:
            self.setCurrentRow(-1)
            self.clearSelection()
