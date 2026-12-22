"""Loop principal: acha a janela do vídeo -> analisa o quadro -> envia a cor de cada lâmpada.

Fora do vídeo, cada lâmpada volta para a luz que estava antes. Lâmpadas que não
responderem no começo continuam sendo procuradas em segundo plano."""
from __future__ import annotations

import threading
import time

from .bulb import BulbSender, make_light
from .capture import DRM_SITES, VideoRegion, covered, find_target, grab_window
from .engine import PROFILES, LightChannel, SceneAnalyzer

# Cena escura: apaga abaixo de DARK_OFF por DARK_DELAY s; reacende acima de DARK_ON.
DARK_OFF = 0.035
DARK_ON = 0.07
DARK_DELAY = 1.5
IDLE_AFTER = 1.5   # segundos sem a janela do vídeo até voltar à luz normal
FIND_EVERY = 0.5   # com que frequência procurar a janela
RETRY_EVERY = 30   # s entre tentativas de reconectar lâmpadas que não responderam


class LightRun:
    def __init__(self, light_id: str, info: dict):
        self.id = light_id
        self.info = info
        self.name = info.get("name", light_id)
        self.bulb = make_light(light_id, info)
        self.sender: BulbSender | None = None
        self.channel = LightChannel(info.get("position", "full"))
        self.error = None
        self.ok = False
        self.connecting = False
        self.identify_until = 0.0

    def connect(self):
        self.connecting = True
        try:
            self.bulb.connect()
            self.error, self.ok = None, True
        except Exception as e:
            self.error, self.ok = str(e), False
        finally:
            self.connecting = False
        return self.ok


class AmbiRunner:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.profile = PROFILES[cfg.get("profile", "rapida")]
        self.scene = SceneAnalyzer()
        self.lights_lock = threading.RLock()
        self.active: list[LightRun] = []
        self.offline: list[LightRun] = [LightRun(k, v) for k, v in cfg["lights"].items() if v.get("enabled")]
        self.thread: threading.Thread | None = None
        self.running = False
        self.watching = None       # rótulo da fonte (Stremio, YouTube…) ou None
        self.current = (0.0, 0.0, 0.0)
        self.black_since = None
        self.drm_warning = False
        self.dark = False          # lâmpadas apagadas por cena escura
        self.dark_since = None
        self.learned = {}          # id -> (ip, version) que funcionaram, para salvar
        self.stopped = False
        self.region = VideoRegion()  # acha o player em janelas comuns do navegador
        self.region_wid = None

    # ---------- ligar / desligar ----------
    def start(self):
        """Conecta todas ao mesmo tempo e começa assim que a primeira responder;
        as outras entram quando conectarem."""
        if self.running:
            return
        todo = list(self.offline)
        first = threading.Event()
        pending = [len(todo)]

        def connect(l):
            if l.connect():
                self._activate(l)
            with self.lights_lock:
                pending[0] -= 1
            if l.ok or pending[0] == 0:
                first.set()
        for l in todo:
            threading.Thread(target=connect, args=(l,), daemon=True).start()
        first.wait(timeout=90)
        if not self.active:
            self.stop()  # as que ainda estão tentando não devem ligar depois
            raise ConnectionError(next((l.error for l in todo if l.error), "Nenhuma lâmpada respondeu."))
        with self.lights_lock:
            if self.stopped:  # desligaram enquanto conectava
                return
            self.running = True
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
        threading.Thread(target=self._retry_loop, daemon=True).start()

    def _activate(self, l: LightRun):
        with self.lights_lock:
            if self.stopped:
                l.bulb.close()
                return
            l.sender = BulbSender(l.bulb, self.profile.send_hz)
            l.sender.start()
            if l not in self.offline:  # tiraram do vídeo enquanto conectava
                l.bulb.close()
                return
            self.offline.remove(l)
            self.learned[l.id] = (l.bulb.ip, l.bulb.version)
            self.active.append(l)
            if self.watching:
                self._light_watching(l)

    def _retry_loop(self):
        while not self.stopped:
            for _ in range(RETRY_EVERY * 2):
                if not self.running:
                    return
                time.sleep(0.5)
            for l in list(self.offline):
                if self.running and not l.connecting and l.connect():
                    self._activate(l)

    def stop(self):
        with self.lights_lock:
            self.stopped = True
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
        for l in list(self.active):
            l.sender.stop()
            l.sender.join(timeout=2)
            if self.watching:
                self._light_idle(l)
            l.bulb.close()

    # ---------- troca entre vídeo e luz normal ----------
    def _light_watching(self, l: LightRun):
        l.bulb.snapshot()           # lembra a luz atual para devolver depois
        l.channel.reset()
        l.sender.reset()
        l.sender.want_on = l.sender.is_on = True
        l.sender.colour_mode = True
        l.bulb.enter_colour_mode()

    def _light_idle(self, l: LightRun):
        with l.bulb.lock:
            l.sender.colour_mode = False
            l.sender.reset()
        l.bulb.restore()
        l.sender.want_on = l.sender.is_on = True

    def _go_watching(self, label):
        self.scene.reset()
        self.dark, self.dark_since = False, None
        with self.lights_lock:  # uma lâmpada que conecte agora não fica de fora
            for l in list(self.active):
                self._light_watching(l)
            self.watching = label

    def _go_idle(self):
        with self.lights_lock:
            for l in list(self.active):
                self._light_idle(l)
            self.watching = None
        self.dark, self.dark_since = False, None
        self.drm_warning = False

    # ---------- ajustes com o app rodando ----------
    def set_speed(self, profile_key):
        self.cfg["profile"] = profile_key
        self.profile = PROFILES[profile_key]
        for l in list(self.active):
            l.sender.interval = 1.0 / self.profile.send_hz

    def add_light(self, light_id, info):
        """Põe mais uma lâmpada para seguir o vídeo, sem reiniciar as outras."""
        with self.lights_lock:
            if self.stopped or any(l.id == light_id for l in self.active + self.offline):
                return
            l = LightRun(light_id, info)
            self.offline.append(l)

        def connect():
            if l.connect():
                self._activate(l)
        threading.Thread(target=connect, daemon=True).start()

    def remove_light(self, light_id):
        """Tira a lâmpada do vídeo e devolve a conexão aberta (ou None), para o controle
        manual continuar usando. A luz não volta à de antes: quem tirou vai mandar outra."""
        with self.lights_lock:
            l = next((x for x in self.active if x.id == light_id), None)
            if l is None:
                for x in list(self.offline):
                    if x.id == light_id:
                        self.offline.remove(x)
                return None
            self.active.remove(l)
        l.sender.stop()
        l.sender.join(timeout=2)
        with l.bulb.lock:
            l.sender.colour_mode = False
        return l.bulb

    def set_light_value(self, light_id, key, value):
        for l in list(self.active) + list(self.offline):
            if l.id == light_id:
                l.info[key] = value

    def light_colour(self, light_id):
        """(h, s, v, ligada) que o vídeo está mandando para a lâmpada, ou None."""
        for l in list(self.active):
            if l.id == light_id and self.watching and l.sender and l.sender.sent:
                return (*l.sender.sent, l.sender.is_on)
        return None

    def set_position(self, light_id, position):
        for l in list(self.active) + list(self.offline):
            if l.id == light_id:
                l.channel.position = position
                l.channel.reset()

    def identify(self, light_id) -> bool:
        """Faz a lâmpada piscar por alguns segundos, para saber qual é qual."""
        for l in list(self.active):
            if l.id == light_id:
                l.identify_until = time.monotonic() + 3
                if not self.watching:
                    threading.Thread(target=self._blink_idle, args=(l,), daemon=True).start()
                return True
        return False

    def _blink_idle(self, l: LightRun):
        blink(l.bulb, l.sender)

    def light(self, light_id):
        """(LightRun conectada ou None, se esta lâmpada é do AmbiRunner)."""
        for l in list(self.active):
            if l.id == light_id:
                return l, True
        return None, any(l.id == light_id for l in list(self.offline))

    @property
    def errors(self):
        return any(l.sender and l.sender.errors for l in list(self.active))

    def names(self):
        return [l.name for l in list(self.active)], [l.name for l in list(self.offline)]

    # ---------- loop ----------
    def _loop(self):
        target, last_find, last_seen, last_t = None, 0.0, 0.0, time.monotonic()
        while self.running:
            t0 = time.monotonic()
            try:
                if t0 - last_find >= FIND_EVERY:
                    target, last_find = find_target(self.cfg.get("sources")), t0
                rgb = grab_window(target[0]) if target else None
                if rgb is not None and target[2]:  # navegador em janela: só o player
                    if target[0] != self.region_wid:
                        self.region.reset()
                        self.region_wid = target[0]
                    rgb = self.region.crop(rgb, t0)
                    if rgb is not None and covered(target[0], self.region.relative_box()) > 0.5:
                        rgb = None  # outra janela tapou o player
                if rgb is not None:
                    last_seen = t0
                    if self.watching != target[1]:
                        if self.watching is None:
                            self._go_watching(target[1])
                        self.watching = target[1]
                    self._check_drm(rgb)
                    dt = min(0.5, t0 - last_t)
                    self._frame(rgb, dt, t0)
                elif self.watching and t0 - last_seen > IDLE_AFTER:
                    self._go_idle()
            except Exception as e:
                print(f"[AmbiLuz] erro no loop: {e!r}", flush=True)
                time.sleep(1)
            last_t = t0
            dt = time.monotonic() - t0
            wait = 1.0 / self.profile.fps if (self.watching or target) else FIND_EVERY
            if dt < wait:
                time.sleep(wait - dt)

    def _frame(self, rgb, dt, now):
        lights = list(self.active)
        scene = self.scene.frame(rgb, dt, {l.channel.position for l in lights})
        self._check_dark(scene.luma, now)
        mode = self.cfg.get("brightness_mode", "adaptive")
        for i, l in enumerate(lights):
            h, s, v = l.channel.update(scene, self.profile, mode)
            if i == 0:
                self.current = (h, s, v)
            if l.identify_until > now:
                on = int(now * 3) % 2 == 0
                l.sender.submit(0.0, 0.0, 1.0 if on else 0.05)
            else:
                l.sender.submit(h, s, max(0.01, v * float(l.info.get("video_cap", 1.0))))

    def _check_dark(self, luma, now):
        if not self.cfg.get("dark_off", True):
            if self.dark:
                self.dark = False
                for l in list(self.active):
                    l.sender.power(True)
            return
        if luma < DARK_OFF:
            self.dark_since = self.dark_since or now
            if not self.dark and now - self.dark_since >= DARK_DELAY:
                self.dark = True
                for l in list(self.active):
                    l.sender.power(False)
        else:
            self.dark_since = None
            if self.dark and luma > DARK_ON:
                self.dark = False
                for l in list(self.active):
                    l.sender.power(True)

    def _check_drm(self, rgb):
        # Conteúdo protegido (DRM) aparece como preto absoluto na captura.
        if rgb.max() <= 1 / 255:
            self.black_since = self.black_since or time.monotonic()
            self.drm_warning = time.monotonic() - self.black_since > (2 if self.watching in DRM_SITES else 6)
        else:
            self.black_since = None
            self.drm_warning = False


def blink(bulb, sender=None):
    """Pisca branco/azul e volta à luz anterior."""
    if sender:
        with bulb.lock:
            sender.colour_mode = False
    bulb.snapshot()
    bulb.enter_colour_mode()
    for h, s, v in [(0, 0, 1), (240, 1, 1), (0, 0, 1), (240, 1, 1), (0, 0, 1)]:
        bulb.set_hsv(h, s, v)
        time.sleep(0.45)
    bulb.restore()


def identify_offline(light_id: str, info: dict):
    """Pisca uma lâmpada sem o AmbiLuz estar ligado."""
    b = make_light(light_id, info)
    try:
        b.connect(attempts=1)
        blink(b)
    finally:
        b.close()
