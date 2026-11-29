"""Peças visuais do menu: paleta de cores em bolinhas e o controle de brilho.

São NSViews colocadas dentro de itens do menu. O menu continua aberto ao clicar, para
dar para experimentar várias cores e ver a lâmpada mudando."""
from __future__ import annotations

import objc
from AppKit import (NSBezierPath, NSColor, NSImage, NSImageView, NSMakeRect, NSSlider,
                    NSTrackingActiveAlways, NSTrackingArea, NSTrackingInVisibleRect,
                    NSTrackingMouseEnteredAndExited, NSTrackingMouseMoved, NSView)

SIZE = 24      # diâmetro da bolinha
GAP = 12       # espaço entre bolinhas
PAD_X = 18     # margem esquerda, alinhada com o texto dos itens do menu
PAD_Y = 5
COLUMNS = 8
WIDTH = PAD_X * 2 + COLUMNS * SIZE + (COLUMNS - 1) * GAP


class Swatch:
    def __init__(self, name, rgb, value):
        self.name = name
        self.rgb = rgb       # cor desenhada (0..1)
        self.value = value   # o que vai para o callback

    def nscolor(self):
        r, g, b = self.rgb
        return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


class SwatchGrid(NSView):
    """Grade de bolinhas coloridas. Clique escolhe; passar o mouse mostra o nome."""

    @classmethod
    @objc.python_method
    def make(cls, swatches, on_pick, on_hover=None):
        rows = (len(swatches) + COLUMNS - 1) // COLUMNS
        h = PAD_Y * 2 + rows * SIZE + (rows - 1) * GAP
        v = cls.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, h))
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
    def _rect(self, i):
        row, col = divmod(i, COLUMNS)
        return NSMakeRect(PAD_X + col * (SIZE + GAP), PAD_Y + row * (SIZE + GAP), SIZE, SIZE)

    @objc.python_method
    def _index_at(self, event):
        p = self.convertPoint_fromView_(event.locationInWindow(), None)
        for i in range(len(self.swatches)):
            r = self._rect(i)
            # área de clique um pouco maior que a bolinha
            if r.origin.x - GAP / 2 <= p.x <= r.origin.x + SIZE + GAP / 2 and \
               r.origin.y - GAP / 2 <= p.y <= r.origin.y + SIZE + GAP / 2:
                return i
        return None

    @objc.python_method
    def select(self, i):
        self.selected = i
        self.setNeedsDisplay_(True)

    @objc.python_method
    def select_value(self, pred):
        self.select(next((i for i, s in enumerate(self.swatches) if pred(s.value)), None))

    def drawRect_(self, dirty):
        edge = NSColor.labelColor().colorWithAlphaComponent_(0.18)
        for i, sw in enumerate(self.swatches):
            r = self._rect(i)
            dot = NSBezierPath.bezierPathWithOvalInRect_(r)
            sw.nscolor().setFill()
            dot.fill()
            edge.setStroke()
            dot.setLineWidth_(0.5)
            dot.stroke()
            if i == self.selected or i == self.hover:
                ring = NSBezierPath.bezierPathWithOvalInRect_(
                    NSMakeRect(r.origin.x - 3.5, r.origin.y - 3.5, SIZE + 7, SIZE + 7))
                if i == self.selected:
                    NSColor.labelColor().setStroke()
                    ring.setLineWidth_(2.0)
                else:
                    NSColor.secondaryLabelColor().setStroke()
                    ring.setLineWidth_(1.0)
                ring.stroke()

    def updateTrackingAreas(self):
        for a in list(self.trackingAreas()):
            self.removeTrackingArea_(a)
        opts = (NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved | NSTrackingActiveAlways
                | NSTrackingInVisibleRect)
        self.addTrackingArea_(NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), opts, self, None))
        objc.super(SwatchGrid, self).updateTrackingAreas()

    @objc.python_method
    def _set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.setNeedsDisplay_(True)
            if self.on_hover:
                self.on_hover(None if i is None else self.swatches[i].name)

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
            self.select(i)
            self.on_pick(self.swatches[i].value)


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


class ColorPanelTarget(objc.lookUpClass("NSObject")):
    """Recebe as mudanças da roda de cores do macOS (NSColorPanel)."""

    @classmethod
    @objc.python_method
    def make(cls, on_color):
        t = cls.alloc().init()
        t.on_color = on_color
        return t

    def colorChanged_(self, panel):
        from AppKit import NSColorSpace
        c = panel.color().colorUsingColorSpace_(NSColorSpace.sRGBColorSpace())
        if c is not None:
            self.on_color(c.hueComponent() * 360, c.saturationComponent(), c.brightnessComponent())


def open_color_panel(target, h, s, v, title):
    from AppKit import NSApp, NSColorPanel
    panel = NSColorPanel.sharedColorPanel()
    panel.setTarget_(None)  # não reenviar a cor atual ao abrir
    panel.setShowsAlpha_(False)
    try:
        from AppKit import NSColorPanelModeWheel
        panel.setMode_(NSColorPanelModeWheel)
    except ImportError:
        pass
    panel.setColor_(NSColor.colorWithCalibratedHue_saturation_brightness_alpha_(h / 360, s, max(v, 0.05), 1))
    panel.setContinuous_(True)
    panel.setTarget_(target)
    panel.setAction_("colorChanged:")
    panel.setTitle_(title)
    NSApp.activateIgnoringOtherApps_(True)
    panel.makeKeyAndOrderFront_(None)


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
        for a in list(self.trackingAreas()):
            self.removeTrackingArea_(a)
        opts = (NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved | NSTrackingActiveAlways
                | NSTrackingInVisibleRect)
        self.addTrackingArea_(NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), opts, self, None))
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
