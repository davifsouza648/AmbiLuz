"""Loop principal: acha a janela do vídeo -> calcula a cor -> envia para a lâmpada.

Só reage ao Stremio e ao YouTube em tela cheia no Firefox; fora disso a lâmpada
volta para a luz que estava antes."""
from __future__ import annotations

import threading
import time

from .bulb import Bulb, BulbSender
from .capture import find_target, grab_window
from .engine import ColorEngine

# Cena escura: apaga abaixo de DARK_OFF por DARK_DELAY s; reacende acima de DARK_ON.
DARK_OFF = 0.035
DARK_ON = 0.07
DARK_DELAY = 1.5
IDLE_AFTER = 1.5   # segundos sem a janela do vídeo até voltar à luz normal
FIND_EVERY = 0.5   # com que frequência procurar a janela


class AmbiRunner:
    def __init__(self, cfg: dict, on_status=None):
        self.cfg = cfg
        self.on_status = on_status or (lambda msg: None)
        self.engine = ColorEngine(cfg["profile"], cfg["max_brightness"])
        self.bulb: Bulb | None = None
        self.sender: BulbSender | None = None
        self.thread: threading.Thread | None = None
        self.running = False
        self.watching = None       # "Stremio" / "YouTube" / None
        self.current = (0.0, 0.0, 0.0)
        self.capture_ms = 0.0
        self.black_since = None
        self.drm_warning = False
        self.dark = False          # lâmpada apagada por cena escura
        self.dark_since = None

    def start(self):
        if self.running:
            return
        c = self.cfg
        self.bulb = Bulb(c["device_id"], c["ip"], c["local_key"], c["version"])
        self.on_status("Conectando à lâmpada…")
        self.bulb.connect()
        c["version"] = self.bulb.version
        if self.bulb.ip and self.bulb.ip != "Auto":
            c["ip"] = self.bulb.ip
        self.sender = BulbSender(self.bulb, c["send_hz"])
        self.sender.start()
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self.on_status("Ativo")

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
        if self.sender:
            self.sender.stop()
            self.sender.join(timeout=2)
        if self.bulb:
            if self.watching:
                self._go_idle()
            self.bulb.close()
        self.on_status("Parado")

    # ---------- troca entre vídeo e luz normal ----------
    def _go_watching(self, label):
        self.bulb.snapshot()           # lembra a luz atual para devolver depois
        self.engine.smoother.init = False
        self.dark, self.dark_since = False, None
        self.sender.reset()
        self.sender.want_on = self.sender.is_on = True
        self.sender.colour_mode = True
        self.bulb.enter_colour_mode()
        self.watching = label

    def _go_idle(self):
        with self.bulb.lock:
            self.sender.colour_mode = False
            self.sender.reset()
        self.bulb.restore()
        self.sender.want_on = self.sender.is_on = True
        self.dark, self.dark_since = False, None
        self.watching = None
        self.drm_warning = False

    def set_speed(self, profile, fps, send_hz):
        """Troca a velocidade com o app rodando."""
        self.cfg.update(profile=profile, fps=fps, send_hz=send_hz)
        self.engine.set_profile(profile)
        if self.sender:
            self.sender.interval = 1.0 / send_hz

    def _loop(self):
        target, last_find, last_seen = None, 0.0, 0.0
        while self.running:
            t0 = time.monotonic()
            try:
                if t0 - last_find >= FIND_EVERY:
                    target, last_find = find_target(), t0
                rgb = grab_window(target[0]) if target else None
                if rgb is not None:
                    last_seen = t0
                    if self.watching != target[1]:
                        if self.watching is None:
                            self._go_watching(target[1])
                        self.watching = target[1]
                    self._check_drm(rgb)
                    h, s, v = self.engine.process(rgb)
                    self.current = (h, s, v)
                    self._check_dark(t0)
                    self.sender.submit(h, s, v)
                elif self.watching and t0 - last_seen > IDLE_AFTER:
                    self._go_idle()
            except Exception as e:
                self.on_status(f"Erro: {e}")
                time.sleep(1)
            self.capture_ms = (time.monotonic() - t0) * 1000
            dt = time.monotonic() - t0
            wait = 1.0 / self.cfg["fps"] if (self.watching or target) else FIND_EVERY
            if dt < wait:
                time.sleep(wait - dt)

    def _check_dark(self, now):
        if not self.cfg.get("dark_off", True):
            if self.dark:
                self.dark = False
                self.sender.power(True)
            return
        luma = self.engine.last_luma
        if luma < DARK_OFF:
            self.dark_since = self.dark_since or now
            if not self.dark and now - self.dark_since >= DARK_DELAY:
                self.dark = True
                self.sender.power(False)
        else:
            self.dark_since = None
            if self.dark and luma > DARK_ON:
                self.dark = False
                self.sender.power(True)

    def _check_drm(self, rgb):
        # Conteúdo protegido (DRM) aparece como preto absoluto na captura.
        if rgb.max() <= 1 / 255:
            self.black_since = self.black_since or time.monotonic()
            self.drm_warning = time.monotonic() - self.black_since > 6
        else:
            self.black_since = None
            self.drm_warning = False
