"""Som de um app pelo PipeWire (Fase 4)."""
from __future__ import annotations

from ...audio import AudioBuffer, AudioError


class AppAudio(AudioBuffer):
    def __init__(self, app: str):
        super().__init__()
        self.app = app

    def start(self):
        raise AudioError("a captura do som ainda não funciona no Linux")

    def stop(self):
        pass
