"""Seguir o Spotify: as lâmpadas ficam nas cores da música e pulsam com o grave.

Só reage com o Spotify tocando. As cores marcantes do Canvas (a capa animada, lida da
janela do Spotify quando está na tela) ou da capa do álbum viram a paleta; a cada
compasso (4 batidas) as lâmpadas passam para a próxima cor, e com várias lâmpadas cada
uma fica numa cor da paleta. Tocando, a luz é sempre colorida: branco forte pulsando
cansa. O brilho escolhido no menu é o máximo das batidas: entre
uma e outra a luz cai até perto de FLOOR dele, o que dá o efeito "dançante". Com o
Spotify pausado ou fechado, a lâmpada volta para a luz escolhida na roda ou nos brancos.

O grave é medido por FFT (35 a 150 Hz, onde ficam bumbo e baixo) só no som do Spotify, e
comparado com os últimos segundos da própria música: assim funciona igual num volume
baixo ou alto, numa música calma ou numa eletrônica."""
from __future__ import annotations

import math
import threading
import time
from collections import deque

import numpy as np

from .audio import RATE, AppAudio, AppNotRunning, NoPermission
from .bulb import BulbSender, make_light
from .engine import led_hue
from .runner import blink
from .spotify import BUNDLE, CanvasReader, SpotifyWatcher

HZ = 30               # análises por segundo
WINDOW = 2048         # amostras por análise (~43 ms)
BASS = (35, 150)      # Hz
HISTORY = 4.0         # s de música usados como referência do que é "grave forte"
FLOOR = 0.15          # brilho entre batidas, em relação ao máximo
CALM = 0.6            # brilho tocando, mas num trecho em silêncio
RELEASE = 0.14        # s para a luz cair depois da batida
SILENCE = 1e-3        # RMS abaixo disso é silêncio (~ -60 dBFS)
BEATS_PER_COLOUR = 4  # troca de cor a cada compasso
MAX_HOLD = 8.0        # s no máximo numa cor (músicas sem batida marcada)
FADE = 0.15           # s da troca de cor no ritmo
IDLE_FADE = 0.8       # s para voltar à luz escolhida quando o Spotify para
SEND_HZ = 15
RETRY_EVERY = 15      # s entre tentativas de reconectar uma lâmpada
AUDIO_STALE = 3.0     # s tocando sem som chegando: recomeça a captura (Spotify reaberto)
AUDIO_RETRY = 20.0    # s depois de uma falha até tentar capturar o som de novo
# música com capa cinza e sem Canvas, e a luz escolhida é branca: violeta, magenta e azul
FALLBACK = [(275.0, 0.85), (318.0, 0.8), (228.0, 0.9)]


def _k(dt, tau):
    return 1.0 if tau <= 0 else 1 - math.exp(-dt / tau)


class BassMeter:
    def __init__(self):
        self.hist = deque(maxlen=int(HISTORY * HZ))
        self.env = 0.0
        self.quiet = 0.0
        self.t = 0.0
        self.armed = True
        self.last_beat = -1.0
        self.window = np.hanning(WINDOW).astype(np.float32)
        freqs = np.fft.rfftfreq(WINDOW, 1 / RATE)
        self.band = (freqs >= BASS[0]) & (freqs <= BASS[1])

    def update(self, x: np.ndarray, dt: float) -> tuple[float, bool, bool]:
        """(0..1 o quanto o grave está forte agora, se está em silêncio, se é uma batida)."""
        self.t += dt
        rms = float(np.sqrt(np.mean(x * x)))
        self.quiet = self.quiet + dt if rms < SILENCE else 0.0
        if self.quiet > 1.0:
            self.hist.clear()
            self.env = 0.0
            return 0.0, True, False
        spec = np.abs(np.fft.rfft(x * self.window)) ** 2
        db = 10 * math.log10(float(spec[self.band].sum()) + 1e-12)
        self.hist.append(db)
        lo = float(np.percentile(self.hist, 15))
        hi = max(float(np.percentile(self.hist, 97)), lo + 9.0)
        target = min(1.0, max(0.0, (db - lo) / (hi - lo)))
        if target > self.env:
            self.env = target  # batida: na hora
        else:
            self.env += (target - self.env) * _k(dt, RELEASE)
        beat = False
        if self.armed and target >= 0.8 and self.t - self.last_beat >= 0.25:
            beat, self.armed, self.last_beat = True, False, self.t
        elif self.env < 0.5:
            self.armed = True
        return self.env, False, beat


class MusicLight:
    def __init__(self, light_id: str, info: dict, base: dict):
        self.id = light_id
        self.name = info.get("name", light_id)
        self.bulb = make_light(light_id, info)
        self.base = base   # luz escolhida: {mode: colour|white, h (LED), s, kelvin, v}
        self.sender: BulbSender | None = None
        self.white = None  # kelvin em que o sender está mandando, ou None (colorido)
        self.x = self.y = None  # cor atual no plano (s·cos h, s·sin h), para trocar suave
        self.error = None
        self.connecting = False
        self.closed = False
        self.last_try = 0.0

    def connect(self):
        self.connecting = True
        self.last_try = time.monotonic()
        try:
            self.bulb.connect(attempts=2)
            sender = BulbSender(self.bulb, SEND_HZ)
            sender.colour_mode = True
            self.white = "?"   # força o primeiro set_mode a mandar o modo
            self.set_mode(None, sender)
            sender.start()
            self.sender, self.error = sender, None
            if self.closed:  # tiraram da música enquanto conectava
                self.close()
        except Exception as e:
            self.error = str(e)
            self.bulb.close()
        finally:
            self.connecting = False

    def set_mode(self, kelvin, sender=None):
        """Luz branca (kelvin) ou colorida (None)."""
        sender = sender or self.sender
        if sender is None or kelvin == self.white:
            return
        with self.bulb.lock:
            sender.white = kelvin
            if kelvin is None:
                self.bulb.enter_colour_mode()
            sender.reset()
        self.white = kelvin

    def colour(self, h, s, dt, tau):
        """Anda suavemente até (h, s) e devolve a cor do momento."""
        x, y = s * math.cos(math.radians(h)), s * math.sin(math.radians(h))
        if self.x is None:
            self.x, self.y = x, y
        else:
            k = _k(dt, tau)
            self.x += (x - self.x) * k
            self.y += (y - self.y) * k
        return math.degrees(math.atan2(self.y, self.x)) % 360, min(1.0, math.hypot(self.x, self.y))

    def identify(self) -> bool:
        """Pisca e volta ao que estava fazendo. False sem conexão."""
        sender = self.sender
        if sender is None:
            return False

        def work():
            blink(self.bulb, sender)
            sender.colour_mode = True
            self.white = "?"
        threading.Thread(target=work, daemon=True).start()
        return True

    def close(self):
        """Para de pulsar e deixa a lâmpada na luz escolhida."""
        self.closed = True
        sender, self.sender = self.sender, None
        if sender:
            sender.stop()
            sender.join(timeout=2)
            b = self.base
            try:
                if b["mode"] == "white":
                    self.bulb.set_white(b["v"], b["kelvin"])
                else:
                    self.bulb.set_colour(b["h"], b["s"], b["v"])
                self.bulb.drain()
            except Exception:
                pass
        self.bulb.close()


class MusicRunner:
    def __init__(self, on_error):
        """on_error(problema) vem de outra thread, no máximo uma vez por problema:
        "audio" (sem permissão de Gravação de Tela e Áudio) ou "automation" (sem permissão
        para ler o Spotify). As lâmpadas continuam seguindo as cores, só não pulsam."""
        self.on_error = on_error
        self.lights: dict[str, MusicLight] = {}
        self.lock = threading.RLock()
        self.spotify: SpotifyWatcher | None = None
        self.canvas: CanvasReader | None = None
        self.source = None   # de onde vêm as cores agora: "canvas" | "capa" | None
        self.audio: AppAudio | None = None
        self.audio_busy = False
        self.audio_retry_at = 0.0
        self.thread = None
        self.silent = True
        self.warned = set()

    def _warn(self, problem):
        if problem not in self.warned:
            self.warned.add(problem)
            self.on_error(problem)

    @property
    def active(self):
        return bool(self.lights)

    @property
    def state(self):
        """playing | paused | stopped | closed | denied (do Spotify)."""
        return self.spotify.state if self.spotify else "closed"

    @property
    def track(self):
        return self.spotify.track if self.spotify else None

    def add(self, light_id, info, base):
        """Começa a seguir o Spotify nesta lâmpada. Bloqueia enquanto conecta (chame numa thread)."""
        with self.lock:
            if light_id in self.lights:
                self.lights[light_id].base = base
                return
            ml = self.lights[light_id] = MusicLight(light_id, info, base)
            if self.spotify is None:
                self.spotify = SpotifyWatcher()
                self.spotify.start()
                self.canvas = CanvasReader(self.spotify)
                self.canvas.start()
                self.thread = threading.Thread(target=self._loop, args=(self.spotify,), daemon=True)
                self.thread.start()
        ml.connect()

    def remove(self, light_id):
        """Para esta lâmpada e fecha a conexão. Bloqueia (chame numa thread)."""
        with self.lock:
            ml = self.lights.pop(light_id, None)
            watcher = canvas = audio = None
            if not self.lights:
                watcher, self.spotify = self.spotify, None
                canvas, self.canvas = self.canvas, None
                audio, self.audio = self.audio, None
        if ml:
            ml.close()
        if watcher:
            watcher.stop()
        if canvas:
            canvas.stop()
        if audio:
            audio.stop()

    def stop(self):
        for lid in list(self.lights):
            self.remove(lid)

    def set_base(self, light_id, base):
        ml = self.lights.get(light_id)
        if ml:
            ml.base = base

    def identify(self, light_id) -> bool:
        """Pisca a lâmpada e volta para a música."""
        ml = self.lights.get(light_id)
        return ml is not None and ml.identify()

    def light(self, light_id):
        """(cor (h LED, s, v) enviada agora ou None, erro ou None) desta lâmpada."""
        ml = self.lights.get(light_id)
        if ml is None:
            return None, None
        sent = ml.sender.sent if ml.sender and ml.white is None else None
        return sent, (None if ml.sender else (ml.error or "conectando"))

    # ---------- som ----------
    def _start_audio(self, watcher):
        audio = AppAudio(BUNDLE)
        try:
            audio.start()
        except AppNotRunning:
            audio = None
        except Exception as e:
            audio = None
            self.audio_retry_at = time.monotonic() + AUDIO_RETRY
            print(f"[AmbiLuz] som do Spotify: {e}", flush=True)
            if isinstance(e, NoPermission):
                self._warn("audio")
        finally:
            self.audio_busy = False
        with self.lock:
            if audio and self.spotify is watcher and self.audio is None:
                self.audio = audio
                audio = None
        if audio:
            audio.stop()

    def _manage_audio(self, watcher, now):
        """Captura o som só com o Spotify tocando; recomeça se o Spotify foi reaberto."""
        a = self.audio
        if watcher.state == "closed" and a:
            self.audio = None
            threading.Thread(target=a.stop, daemon=True).start()
        elif watcher.playing and not self.audio_busy and now >= self.audio_retry_at:
            stale = a and now - max(a.last_t, a.started) > AUDIO_STALE
            if a is None or stale:
                if stale:
                    self.audio = None
                    threading.Thread(target=a.stop, daemon=True).start()
                self.audio_busy = True
                threading.Thread(target=self._start_audio, args=(watcher,), daemon=True).start()

    # ---------- loop ----------
    def _loop(self, watcher):
        meter = BassMeter()
        last = time.monotonic()
        rel = 1.0
        canvas = self.canvas
        track_id, offset, beats, changed_at = None, 0, 0, 0.0
        while self.spotify is watcher:
            t0 = time.monotonic()
            dt, last = min(0.2, t0 - last), t0
            if watcher.state == "denied":
                self._warn("automation")
            self._manage_audio(watcher, t0)
            a = self.audio
            playing = watcher.playing
            x = None
            if playing and a:
                x, got = a.latest(WINDOW)
                if t0 - got > 1.0:
                    x = None
            if x is None:
                x = np.zeros(WINDOW, np.float32)
            level, silent, beat = meter.update(x, dt)
            self.silent = silent

            track = watcher.track
            if track and track.id != track_id:  # outra música: começa pela cor mais presente
                track_id, offset, beats, changed_at = track.id, 0, 0, t0
            palette, self.source = [], None
            if playing and canvas and canvas.fresh:
                palette, self.source = canvas.palette, "canvas"
            elif playing and track and track.palette:
                palette, self.source = track.palette, "capa"
            if playing and len(palette or FALLBACK) > 1:
                if beat:
                    beats += 1
                    if beats % BEATS_PER_COLOUR == 0:
                        offset, changed_at = offset + 1, t0
                if t0 - changed_at > MAX_HOLD:
                    offset, changed_at = offset + 1, t0

            if playing and not silent:
                rel = FLOOR + (1 - FLOOR) * level ** 1.4
            else:  # trecho em silêncio: calma; Spotify parado: a luz escolhida
                rel += ((CALM if playing else 1.0) - rel) * _k(dt, IDLE_FADE)

            for i, ml in enumerate(sorted(self.lights.values(), key=lambda m: m.id)):
                if ml.sender is None:
                    if not ml.connecting and t0 - ml.last_try > RETRY_EVERY:
                        threading.Thread(target=ml.connect, daemon=True).start()
                    continue
                b = ml.base
                v = max(0.01, b["v"] * rel)
                colours = palette or (FALLBACK if playing and b["mode"] == "white" else None)  # tocando, nunca branco
                if colours:
                    sh, ss = colours[(offset + i) % len(colours)]
                    ml.set_mode(None)
                    h, s = ml.colour(led_hue(sh), ss, dt, FADE)
                    ml.sender.submit(h, s, v)
                elif b["mode"] == "white":
                    ml.set_mode(b["kelvin"])
                    ml.x = None
                    ml.sender.submit(0.0, 0.0, v)
                else:
                    ml.set_mode(None)
                    h, s = ml.colour(b["h"], b["s"], dt, IDLE_FADE)
                    ml.sender.submit(h, s, v)
            dt = time.monotonic() - t0
            if dt < 1 / HZ:
                time.sleep(1 / HZ - dt)
