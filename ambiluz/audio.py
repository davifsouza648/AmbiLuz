"""Som de um app só (o Spotify): um vídeo ou uma notificação tocando junto não atrapalha.

Aqui fica o que é igual em todo sistema; quem captura é platform/<sistema>/audio.py."""
from __future__ import annotations

import threading
import time

import numpy as np

RATE = 48000
KEEP = 8192   # amostras guardadas (~170 ms)


class AudioError(Exception):
    pass


class AppNotRunning(AudioError):
    pass


class NoPermission(AudioError):
    pass


class AudioBuffer:
    """As últimas KEEP amostras (float32, mono, RATE). Os backends herdam e chamam _samples()."""

    def __init__(self):
        self.buf = np.zeros(KEEP, np.float32)
        self.lock = threading.Lock()
        self.started = 0.0
        self.last_t = 0.0

    def start(self):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def _samples(self, x: np.ndarray):
        n = min(len(x), KEEP)
        with self.lock:
            self.buf = np.roll(self.buf, -n)
            self.buf[-n:] = x[-n:]
            self.last_t = time.monotonic()

    def latest(self, n: int) -> tuple[np.ndarray, float]:
        """As últimas n amostras e quando chegaram (monotonic)."""
        with self.lock:
            return self.buf[-n:].copy(), self.last_t


def AppAudio(app: str) -> AudioBuffer:
    """Captura o som do app (bundle id no macOS, nome no Linux)."""
    from .platform import backend
    return backend("audio").AppAudio(app)
