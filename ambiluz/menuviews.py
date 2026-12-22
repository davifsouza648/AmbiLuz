"""Peças visuais do menu: cartões das lâmpadas, roda de cores, brancos, brilho e chaves.

São NSViews colocadas dentro de itens do menu. O menu continua aberto ao clicar, para
dar para experimentar várias cores e ver a lâmpada mudando."""
from __future__ import annotations

import numpy as np
import objc
from AppKit import (NSBezierPath, NSColor, NSImage, NSImageView, NSMakeRect, NSSlider,
                    NSTrackingActiveAlways, NSTrackingArea, NSTrackingInVisibleRect,
                    NSTrackingMouseEnteredAndExited, NSTrackingMouseMoved, NSView)

WIDTH = 312    # largura dos controles do menu
PAD_X = 18     # margem esquerda, alinhada com o texto dos itens do menu
PAD_Y = 5
PANE_H = 166   # altura da roda de cores e da lista de brancos
WHEEL_D = 152  # diâmetro da roda
ROW_H = 30     # linha da lista de brancos


class Swatch:
    def __init__(self, name, rgb, value, detail=""):
        self.name = name
        self.rgb = rgb       # cor desenhada (0..1)
        self.value = value   # o que vai para o callback
        self.detail = detail

    def nscolor(self):
        r, g, b = self.rgb
        return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


def _tracking(view):
    for a in list(view.trackingAreas()):
        view.removeTrackingArea_(a)
    opts = (NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved | NSTrackingActiveAlways
            | NSTrackingInVisibleRect)
    view.addTrackingArea_(NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
        view.bounds(), opts, view, None))


def _point(view, event):
    return view.convertPoint_fromView_(event.locationInWindow(), None)


# ---------- roda de cores ----------
def _hsv_rgb(h, s):
    """h e s em arrays 0..1, valor 1 -> r, g, b."""
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = 1 - s, 1 - f * s, 1 - (1 - f) * s
    one = np.ones_like(h)
    r = np.choose(i, [one, q, p, p, t, one])
    g = np.choose(i, [t, one, one, q, p, p])
    b = np.choose(i, [p, p, t, one, one, q])
    return r, g, b


def _wheel_image(d, scale=2):
    """Matiz em volta (vermelho à direita, sentido anti-horário), saturação do centro
    (branco) para a borda."""
    import Quartz as Q
    from Foundation import NSData
    n = int(d * scale)
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32) + 0.5
    dx, dy = (xx - n / 2) / (n / 2), (n / 2 - yy) / (n / 2)
    r = np.hypot(dx, dy)
    h = (np.degrees(np.arctan2(dy, dx)) % 360) / 360
    rgb = np.stack(_hsv_rgb(h, np.clip(r, 0, 1)), axis=-1)
    alpha = np.clip((1 - r) * n / 2 + 0.5, 0, 1)[..., None]  # borda suave
    px = (np.concatenate([rgb * alpha, alpha], axis=-1) * 255 + 0.5).astype(np.uint8)
    data = NSData.dataWithBytes_length_(px.tobytes(), px.nbytes)
    img = Q.CGImageCreate(n, n, 8, 32, n * 4, Q.CGColorSpaceCreateWithName(Q.kCGColorSpaceSRGB),
                          Q.kCGImageAlphaPremultipliedLast, Q.CGDataProviderCreateWithCFData(data),
                          None, True, Q.kCGRenderingIntentDefault)
    return NSImage.alloc().initWithCGImage_size_(img, (d, d))


class ColorWheel(NSView):
    """Roda de cores: clicar ou arrastar escolhe matiz (0..360, cor da tela) e saturação."""

    @classmethod
    @objc.python_method
    def make(cls, on_pick, on_hover=None):
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, PANE_H))
        v.on_pick = on_pick
        v.on_hover = on_hover
        v.image = _wheel_image(WHEEL_D)
        v.mark = None       # (h, s) escolhida, ou None
        v.dragging = False
        return v

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    @objc.python_method
    def set_mark(self, hs):
        if hs != self.mark:
            self.mark = hs
            self.setNeedsDisplay_(True)

    @objc.python_method
    def _rect(self):
        return NSMakeRect((WIDTH - WHEEL_D) / 2, (PANE_H - WHEEL_D) / 2, WHEEL_D, WHEEL_D)

    @objc.python_method
    def _hs(self, event, clamp):
        """(h, s) no ponto do mouse; fora da roda, None (ou a borda, se clamp)."""
        import math
        p = _point(self, event)
        dx, dy = (p.x - WIDTH / 2) / (WHEEL_D / 2), (PANE_H / 2 - p.y) / (WHEEL_D / 2)
        r = math.hypot(dx, dy)
        if r > 1.04 and not clamp:
            return None
        return math.degrees(math.atan2(dy, dx)) % 360, min(1.0, r)

    def drawRect_(self, dirty):
        import colorsys
        import math
        from AppKit import NSCompositingOperationSourceOver, NSZeroRect
        r = self._rect()
        self.image.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
            r, NSZeroRect, NSCompositingOperationSourceOver, 1.0, True, None)
        edge = NSBezierPath.bezierPathWithOvalInRect_(r)
        NSColor.labelColor().colorWithAlphaComponent_(0.15).setStroke()
        edge.setLineWidth_(0.5)
        edge.stroke()
        if self.mark is None:
            return
        h, s = self.mark
        x = WIDTH / 2 + math.cos(math.radians(h)) * s * WHEEL_D / 2
        y = PANE_H / 2 - math.sin(math.radians(h)) * s * WHEEL_D / 2
        dot = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x - 8, y - 8, 16, 16))
        NSColor.colorWithSRGBRed_green_blue_alpha_(*colorsys.hsv_to_rgb(h / 360, s, 1.0), 1.0).setFill()
        dot.fill()
        NSColor.whiteColor().setStroke()
        dot.setLineWidth_(3)
        dot.stroke()
        ring = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x - 9.5, y - 9.5, 19, 19))
        NSColor.blackColor().colorWithAlphaComponent_(0.35).setStroke()
        ring.setLineWidth_(0.75)
        ring.stroke()

    def updateTrackingAreas(self):
        _tracking(self)
        objc.super(ColorWheel, self).updateTrackingAreas()

    @objc.python_method
    def _hover(self, hs):
        if self.on_hover:
            self.on_hover(hs)

    def mouseMoved_(self, event):
        if not self.dragging:
            self._hover(self._hs(event, False))

    def mouseExited_(self, event):
        self._hover(None)

    @objc.python_method
    def _pick(self, hs):
        h, s = round(hs[0], 1), round(hs[1], 3)
        self.set_mark((h, s))
        self.on_pick(h, s)
        self._hover((h, s))

    def mouseDown_(self, event):  # sem isso o menu trata o clique e fecha
        hs = self._hs(event, False)
        self.dragging = hs is not None
        if hs:
            self._pick(hs)

    def mouseDragged_(self, event):
        if self.dragging:
            self._pick(self._hs(event, True))

    def mouseUp_(self, event):
        if self.dragging:
            self._pick(self._hs(event, True))
        self.dragging = False


class WhiteList(NSView):
    """Lista de brancos: bolinha, nome e temperatura, como uma lista de ajustes."""

    @classmethod
    @objc.python_method
    def make(cls, swatches, on_pick, on_hover=None):
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, PANE_H))
        v.swatches = swatches
        v.on_pick = on_pick
        v.on_hover = on_hover
        v.hover = None
        v.selected = None
        return v

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    @objc.python_method
    def _row(self, i):
        top = (PANE_H - ROW_H * len(self.swatches)) / 2
        return NSMakeRect(PAD_X - 8, top + i * ROW_H, WIDTH - 2 * PAD_X + 16, ROW_H)

    @objc.python_method
    def _index_at(self, event):
        from AppKit import NSPointInRect
        p = _point(self, event)
        return next((i for i in range(len(self.swatches)) if NSPointInRect(p, self._row(i))), None)

    @objc.python_method
    def select_value(self, pred):
        i = next((i for i, s in enumerate(self.swatches) if pred(s.value)), None)
        if i != self.selected:
            self.selected = i
            self.setNeedsDisplay_(True)

    def drawRect_(self, dirty):
        from AppKit import NSFont, NSFontAttributeName
        from Foundation import NSString
        font, small = NSFont.menuFontOfSize_(0), NSFont.systemFontOfSize_(11.5)
        edge = NSColor.labelColor().colorWithAlphaComponent_(0.2)
        for i, sw in enumerate(self.swatches):
            r = self._row(i)
            if i == self.selected or i == self.hover:
                bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(
                    r.origin.x, r.origin.y + 2, r.size.width, r.size.height - 4), 7, 7)
                (NSColor.controlAccentColor().colorWithAlphaComponent_(0.18) if i == self.selected
                 else NSColor.labelColor().colorWithAlphaComponent_(0.06)).setFill()
                bg.fill()
            cy = r.origin.y + ROW_H / 2
            dot = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(PAD_X, cy - 9, 18, 18))
            sw.nscolor().setFill()
            dot.fill()
            edge.setStroke()
            dot.setLineWidth_(0.5)
            dot.stroke()
            _text(sw.name, NSMakeRect(PAD_X + 28, cy - 9, 170, 18), font, NSColor.labelColor())
            right = WIDTH - PAD_X - (22 if i == self.selected else 0)
            w = NSString.stringWithString_(sw.detail).sizeWithAttributes_({NSFontAttributeName: small}).width
            _text(sw.detail, NSMakeRect(right - w - 2, cy - 7.5, w + 4, 16), small, NSColor.secondaryLabelColor())
            if i == self.selected:
                check = _symbol_image("checkmark", 12, 0.3)
                if check:
                    _draw_image(_tinted(check, NSColor.controlAccentColor()),
                                NSMakeRect(WIDTH - PAD_X - 16, cy - 8, 16, 16))

    def updateTrackingAreas(self):
        _tracking(self)
        objc.super(WhiteList, self).updateTrackingAreas()

    @objc.python_method
    def _set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.setNeedsDisplay_(True)
            if self.on_hover:
                sw = None if i is None else self.swatches[i]
                self.on_hover(sw and f"{sw.name} · {sw.detail}")

    def mouseMoved_(self, event):
        self._set_hover(self._index_at(event))

    def mouseEntered_(self, event):
        self._set_hover(self._index_at(event))

    def mouseExited_(self, event):
        self._set_hover(None)

    def mouseDown_(self, event):
        pass  # sem isso o menu trata o clique e fecha

    def mouseUp_(self, event):
        i = self._index_at(event)
        if i is not None:
            self.selected = i
            self.setNeedsDisplay_(True)
            self.on_pick(self.swatches[i].value)


class ColourTabs(NSView):
    """Abas "Cor" (roda de cores) e "Luz branca" (lista de brancos)."""
    TABS = ("colour", "white")

    @classmethod
    @objc.python_method
    def make(cls, wheel, whites):
        from AppKit import NSSegmentedControl
        seg = NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
            ["Cor", "Luz branca"], 0, None, None)  # 0 = escolhe um
        seg.sizeToFit()
        sh = seg.frame().size.height
        top = 6
        h = top + sh + 4 + PANE_H
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, h))
        seg.setTarget_(v)
        seg.setAction_("changed:")
        if hasattr(seg, "setSegmentDistribution_"):
            seg.setSegmentDistribution_(2)  # partes iguais
        seg.setFrame_(NSMakeRect(PAD_X, top, WIDTH - 2 * PAD_X, sh))
        v.addSubview_(seg)
        for pane in (wheel, whites):
            pane.setFrameOrigin_((0, top + sh + 4))
            v.addSubview_(pane)
        v.seg, v.panes = seg, (wheel, whites)
        v.set_tab("colour")
        return v

    def isFlipped(self):
        return True

    @objc.python_method
    def set_tab(self, tab):
        i = self.TABS.index(tab)
        self.seg.setSelectedSegment_(i)
        for j, pane in enumerate(self.panes):
            pane.setHidden_(j != i)

    def changed_(self, sender):
        self.set_tab(self.TABS[sender.selectedSegment()])


def _symbol(name, fallback):
    img = None
    if hasattr(NSImage, "imageWithSystemSymbolName_accessibilityDescription_"):
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, fallback)
    if img is None:
        return None
    img.setTemplate_(True)
    v = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, 16, 16))
    v.setImage_(img)
    if hasattr(v, "setContentTintColor_"):
        v.setContentTintColor_(NSColor.secondaryLabelColor())
    return v


class BrightnessSlider(NSView):
    """Sol pequeno ─────●──── sol grande. Envia valores de 0.01 a 1 enquanto arrasta."""

    @classmethod
    @objc.python_method
    def make(cls, value, on_change):
        # a altura do controle muda entre versões do macOS (28 px no macOS 15): usa a natural,
        # com folga para a bolinha e a sombra dela não serem cortadas
        s = NSSlider.alloc().initWithFrame_(NSMakeRect(0, 0, 200, 20))
        sh = max(20.0, s.fittingSize().height)
        h = sh + 10
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, h))
        v.on_change = on_change
        icon_w = 16
        left, right = _symbol("sun.min", "menos"), _symbol("sun.max.fill", "mais")
        x0, x1 = PAD_X, WIDTH - PAD_X
        if left and right:
            left.setFrameOrigin_((x0, (h - 16) / 2))
            right.setFrameOrigin_((x1 - icon_w, (h - 16) / 2))
            v.addSubview_(left)
            v.addSubview_(right)
            x0, x1 = x0 + icon_w + 6, x1 - icon_w - 6
        s.setFrame_(NSMakeRect(x0, (h - sh) / 2, x1 - x0, sh))
        s.setMinValue_(1)
        s.setMaxValue_(100)
        s.setDoubleValue_(value * 100)
        s.setContinuous_(True)
        s.setTarget_(v)
        s.setAction_("changed:")
        v.addSubview_(s)
        v.slider = s
        return v

    def changed_(self, sender):
        self.on_change(sender.doubleValue() / 100)

    @objc.python_method
    def set_value(self, value):
        self.slider.setDoubleValue_(value * 100)


def section_header(title):
    """Título de seção do menu (macOS 14+); em versões antigas, um item cinza normal."""
    from AppKit import NSMenuItem
    if hasattr(NSMenuItem, "sectionHeaderWithTitle_"):
        return NSMenuItem.sectionHeaderWithTitle_(title)
    item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
    item.setEnabled_(False)
    return item


# ---------- cartões das lâmpadas ----------
CARD_MARGIN = 12
CARD_GAP = 8
CARD_H = 100
CARD_COLS = 2


def _symbol_image(name, size, weight=0.0):
    from AppKit import NSImageSymbolConfiguration
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is None:
        return None
    return img.imageWithSymbolConfiguration_(NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight))


def _tinted(img, color):
    from AppKit import NSCompositingOperationSourceIn, NSCompositingOperationSourceOver, NSRectFillUsingOperation, NSZeroRect
    size = img.size()
    out = NSImage.alloc().initWithSize_(size)
    out.lockFocus()
    rect = NSMakeRect(0, 0, size.width, size.height)
    img.drawInRect_fromRect_operation_fraction_(rect, NSZeroRect, NSCompositingOperationSourceOver, 1.0)
    color.set()
    NSRectFillUsingOperation(rect, NSCompositingOperationSourceIn)  # pinta só onde há símbolo
    out.unlockFocus()
    return out


def _draw_image(img, rect):
    """Desenha centralizado em rect, sem distorcer, numa view invertida (isFlipped)."""
    from AppKit import NSCompositingOperationSourceOver, NSZeroRect
    s = img.size()
    x = rect.origin.x + (rect.size.width - s.width) / 2
    y = rect.origin.y + (rect.size.height - s.height) / 2
    img.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
        NSMakeRect(x, y, s.width, s.height), NSZeroRect, NSCompositingOperationSourceOver, 1.0, True, None)


def _text(s, rect, font, color):
    from AppKit import (NSFontAttributeName, NSForegroundColorAttributeName, NSLineBreakByTruncatingTail,
                        NSMutableParagraphStyle, NSParagraphStyleAttributeName)
    from Foundation import NSString
    para = NSMutableParagraphStyle.alloc().init()
    para.setLineBreakMode_(NSLineBreakByTruncatingTail)
    NSString.stringWithString_(s).drawInRect_withAttributes_(
        rect, {NSFontAttributeName: font, NSForegroundColorAttributeName: color, NSParagraphStyleAttributeName: para})


class LightCards(NSView):
    """Um cartão por lâmpada, como nos apps de celular: ícone na cor atual, nome, cômodo e
    o que ela está fazendo. Clique no cartão escolhe a lâmpada; no ⏻, liga ou desliga.

    cards: lista de dicts {id, name, room, status, on, rgb (cor do ícone ou None), selected}."""

    @classmethod
    @objc.python_method
    def make(cls, on_select, on_power):
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, CARD_H + 2 * PAD_Y))
        v.on_select = on_select
        v.on_power = on_power
        v.cards = []
        v.hover = None
        return v

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    @objc.python_method
    def set_cards(self, cards):
        if cards == self.cards:
            return
        rows = max(1, (len(cards) + CARD_COLS - 1) // CARD_COLS)
        h = PAD_Y * 2 + rows * CARD_H + (rows - 1) * CARD_GAP
        if abs(self.frame().size.height - h) > 0.5:
            self.setFrameSize_((WIDTH, h))
        self.cards = cards
        self.setNeedsDisplay_(True)

    @objc.python_method
    def _card_rect(self, i):
        w = (WIDTH - 2 * CARD_MARGIN - (CARD_COLS - 1) * CARD_GAP) / CARD_COLS
        row, col = divmod(i, CARD_COLS)
        return NSMakeRect(CARD_MARGIN + col * (w + CARD_GAP), PAD_Y + row * (CARD_H + CARD_GAP), w, CARD_H)

    @objc.python_method
    def _power_rect(self, r):
        return NSMakeRect(r.origin.x + r.size.width - 10 - 26, r.origin.y + 10, 26, 26)

    @objc.python_method
    def _hit(self, event):
        from AppKit import NSPointInRect
        p = self.convertPoint_fromView_(event.locationInWindow(), None)
        for i in range(len(self.cards)):
            r = self._card_rect(i)
            if NSPointInRect(p, r):
                pr = self._power_rect(r)
                big = NSMakeRect(pr.origin.x - 4, pr.origin.y - 4, pr.size.width + 8, pr.size.height + 8)
                return i, NSPointInRect(p, big)
        return None, False

    def drawRect_(self, dirty):
        from AppKit import NSFont, NSFontWeightSemibold
        if not self.cards:
            _text("Nenhuma lâmpada ainda. Use Ajustes → Procurar lâmpadas na rede.",
                  NSMakeRect(PAD_X, PAD_Y + 8, WIDTH - 2 * PAD_X, CARD_H - 16),
                  NSFont.systemFontOfSize_(12), NSColor.secondaryLabelColor())
            return
        accent = NSColor.controlAccentColor()
        for i, c in enumerate(self.cards):
            r = self._card_rect(i)
            bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(r, 12, 12)
            if c["selected"]:
                accent.colorWithAlphaComponent_(0.16).setFill()
                bg.fill()
                accent.setStroke()
                bg.setLineWidth_(1.5)
                bg.stroke()
            else:
                NSColor.labelColor().colorWithAlphaComponent_(0.09 if i == self.hover else 0.05).setFill()
                bg.fill()

            icon_rect = NSMakeRect(r.origin.x + 8, r.origin.y + 6, 40, 40)
            if c["on"] and c["rgb"]:
                col = NSColor.colorWithSRGBRed_green_blue_alpha_(*c["rgb"], 1.0)
                glow = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(icon_rect.origin.x + 2, icon_rect.origin.y + 2, 36, 36))
                col.colorWithAlphaComponent_(0.28).setFill()
                glow.fill()
                img = _symbol_image("lightbulb.fill", 22)
                if img:
                    _draw_image(_tinted(img, col), icon_rect)
                    edge = _symbol_image("lightbulb", 22)
                    if edge:  # contorno discreto: lâmpada amarelo-clara continua visível no menu claro
                        _draw_image(_tinted(edge, NSColor.labelColor().colorWithAlphaComponent_(0.22)), icon_rect)
            else:
                img = _symbol_image("lightbulb", 22)
                if img:
                    _draw_image(_tinted(img, NSColor.labelColor().colorWithAlphaComponent_(0.35)), icon_rect)

            pr = self._power_rect(r)
            dot = NSBezierPath.bezierPathWithOvalInRect_(pr)
            (accent if c["on"] else NSColor.labelColor().colorWithAlphaComponent_(0.12)).setFill()
            dot.fill()
            pw = _symbol_image("power", 11, 0.3)
            if pw:
                _draw_image(_tinted(pw, NSColor.whiteColor() if c["on"] else NSColor.secondaryLabelColor()), pr)

            x, w = r.origin.x + 12, r.size.width - 24
            _text(c["name"], NSMakeRect(x, r.origin.y + 48, w, 17),
                  NSFont.systemFontOfSize_weight_(12.5, NSFontWeightSemibold), NSColor.labelColor())
            _text(c["room"] or "Sem cômodo", NSMakeRect(x, r.origin.y + 64, w, 15),
                  NSFont.systemFontOfSize_(11), NSColor.secondaryLabelColor())
            _text(c["status"], NSMakeRect(x, r.origin.y + 79, w, 15),
                  NSFont.systemFontOfSize_(10.5), NSColor.tertiaryLabelColor())

    def updateTrackingAreas(self):
        _tracking(self)
        objc.super(LightCards, self).updateTrackingAreas()

    def mouseMoved_(self, event):
        i, _ = self._hit(event)
        if i != self.hover:
            self.hover = i
            self.setNeedsDisplay_(True)

    def mouseExited_(self, event):
        self.hover = None
        self.setNeedsDisplay_(True)

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        i, power = self._hit(event)
        if i is None:
            return
        lid = self.cards[i]["id"]
        (self.on_power if power else self.on_select)(lid)


class SwitchRow(NSView):
    """Ícone + texto à esquerda e uma chave (NSSwitch) à direita, como nos ajustes do celular."""

    @classmethod
    @objc.python_method
    def make(cls, symbol, title, on_change):
        from AppKit import NSFont, NSSwitch, NSTextField
        h = 30
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, h))
        v.on_change = on_change
        x = PAD_X
        icon = _symbol(symbol, title)
        if icon:
            icon.setFrameOrigin_((x, (h - 16) / 2))
            v.addSubview_(icon)
            x += 22
        label = NSTextField.labelWithString_(title)
        label.setFont_(NSFont.menuFontOfSize_(0))
        label.sizeToFit()
        label.setFrameOrigin_((x, (h - label.frame().size.height) / 2))
        v.addSubview_(label)
        v.label = label
        sw = NSSwitch.alloc().init()
        sw.setControlSize_(1)  # pequeno
        sw.sizeToFit()
        sz = sw.frame().size
        sw.setFrameOrigin_((WIDTH - PAD_X - sz.width, (h - sz.height) / 2))
        sw.setTarget_(v)
        sw.setAction_("toggled:")
        v.addSubview_(sw)
        v.switch = sw
        return v

    def toggled_(self, sender):
        self.on_change(bool(sender.state()))

    @objc.python_method
    def set_on(self, on):
        self.switch.setState_(1 if on else 0)


class MenuDelegate(objc.lookUpClass("NSObject")):
    """Avisa quando o menu abre (para ler o estado atual das lâmpadas)."""

    @classmethod
    @objc.python_method
    def make(cls, on_open):
        d = cls.alloc().init()
        d.on_open = on_open
        return d

    def menuWillOpen_(self, menu):
        self.on_open()


class QrPanel(objc.lookUpClass("NSObject")):
    """Janela com o QR code do login Tuya. Não trava o menu; fechar ou cancelar chama on_cancel."""

    @classmethod
    @objc.python_method
    def make(cls, on_cancel):
        from AppKit import (NSBackingStoreBuffered, NSButton, NSFloatingWindowLevel, NSPanel, NSTextAlignmentCenter,
                            NSTextField, NSWindowStyleMaskClosable, NSWindowStyleMaskTitled)
        p = cls.alloc().init()
        p.on_cancel = on_cancel
        p.expires = 0.0
        w, h, side = 340, 440, 300
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, w, h), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable, NSBackingStoreBuffered, False)
        panel.setTitle_("Conta Tuya")
        panel.setReleasedWhenClosed_(False)
        panel.setHidesOnDeactivate_(False)
        panel.setLevel_(NSFloatingWindowLevel)
        panel.setDelegate_(p)
        view = panel.contentView()
        help_text = NSTextField.wrappingLabelWithString_(
            "No Smart Life, toque no ícone de leitura (canto superior direito), escaneie o código e confirme o login.")
        help_text.setAlignment_(NSTextAlignmentCenter)
        help_text.setFrame_(NSMakeRect(20, h - 62, w - 40, 50))
        p.image = NSImageView.alloc().initWithFrame_(NSMakeRect((w - side) / 2, 72, side, side))
        p.status = NSTextField.labelWithString_("Gerando o QR code…")
        p.status.setAlignment_(NSTextAlignmentCenter)
        p.status.setFrame_(NSMakeRect(20, 46, w - 40, 20))
        button = NSButton.buttonWithTitle_target_action_("Cancelar", p, "cancel:")
        button.setKeyEquivalent_("\x1b")
        button.setFrame_(NSMakeRect((w - 110) / 2, 8, 110, 32))
        for v in (help_text, p.image, p.status, button):
            view.addSubview_(v)
        p.panel = panel
        panel.center()
        p.show()
        return p

    @objc.python_method
    def show(self):
        from AppKit import NSApplication
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.panel.makeKeyAndOrderFront_(None)

    @objc.python_method
    def set_qr(self, png, seconds):
        import time
        from Foundation import NSData
        self.image.setImage_(NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png))))
        self.expires = time.monotonic() + seconds
        self.tick()

    @objc.python_method
    def tick(self):
        """Atualiza a contagem de validade (chamado de tempos em tempos pelo app)."""
        import time
        if self.expires:
            left = max(0, int(self.expires - time.monotonic()))
            self.status.setStringValue_(f"Novo código em {left // 60}:{left % 60:02d}" if left else "Trocando o código…")

    @objc.python_method
    def close(self):
        """Fecha sem cancelar (o login terminou)."""
        self.on_cancel = None
        self.panel.close()

    def cancel_(self, sender):
        self.panel.close()

    def windowWillClose_(self, notification):
        on_cancel, self.on_cancel = self.on_cancel, None
        if on_cancel:
            on_cancel()
