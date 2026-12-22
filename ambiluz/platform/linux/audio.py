"""Som de um app só pelo PipeWire, com o pw-record ligado direto na saída do app.

Cuidado principal: por padrão, se o app some, o PipeWire liga o gravador ao microfone. Por isso
só começa com o app encontrado, pede ao PipeWire para encerrar em vez de procurar outra origem
(node.dont-fallback e node.dont-reconnect) e confere as ligações antes de usar o som."""
from __future__ import annotations

import itertools
import json
import os
import subprocess
import threading
import time

import numpy as np

from ...audio import KEEP, RATE, AppNotRunning, AudioBuffer, AudioError

LATENCY = "20ms"
LINK_TIMEOUT = 2.0      # s para o PipeWire fazer a ligação
NOT_FOUND_WAIT = 1.0    # s antes de dizer que não achou: quem chama tenta de novo em seguida

_count = itertools.count(1)


def dump() -> list[dict]:
    """Tudo o que existe no PipeWire agora."""
    try:
        r = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5)
        return json.loads(r.stdout)
    except FileNotFoundError:
        raise AudioError("falta o pw-dump: instale o pacote pipewire-utils") from None
    except (subprocess.TimeoutExpired, ValueError):
        raise AudioError("o PipeWire não respondeu") from None


def _props(o) -> dict:
    return (o.get("info") or {}).get("props") or {}


def find_stream(objects, app: str):
    """(id, serial) da saída de som do app, de preferência a que está tocando, ou None."""
    found = []
    for o in objects:
        p = _props(o)
        if not o.get("type", "").endswith(":Node") or p.get("media.class") != "Stream/Output/Audio":
            continue
        names = (p.get(k) for k in ("application.name", "node.name", "application.process.binary"))
        if app in (str(n).lower() for n in names if n):
            found.append((o["info"].get("state") == "running", p.get("object.serial", 0), o["id"]))
    if not found:
        return None
    _, serial, node = max(found)
    return node, serial


def sources(objects, name: str) -> set[int]:
    """Ids dos nós ligados à entrada do nosso gravador."""
    mine = {o["id"] for o in objects if o.get("type", "").endswith(":Node") and _props(o).get("node.name") == name}
    return {o["info"]["output-node-id"] for o in objects
            if o.get("type", "").endswith(":Link") and o["info"].get("input-node-id") in mine}


class AppAudio(AudioBuffer):
    def __init__(self, app: str):
        super().__init__()
        self.app = app
        self.name = None     # nome do gravador no PipeWire
        self.process: subprocess.Popen | None = None

    def start(self):
        target = find_stream(dump(), self.app)
        if target is None:
            time.sleep(NOT_FOUND_WAIT)
            raise AppNotRunning(self.app)
        node, serial = target
        name = self.name = f"ambiluz-{os.getpid()}-{next(_count)}"
        props = {"node.name": name, "application.name": "AmbiLuz", "media.name": f"Som do {self.app}",
                 "node.dont-fallback": True, "node.dont-reconnect": True, "node.dont-move": True,
                 "state.restore-target": False, "state.restore-props": False}
        self.process = subprocess.Popen(
            ["pw-record", "--target", str(serial), "--raw", "--rate", str(RATE), "--channels", "1",
             "--format", "f32", "--latency", LATENCY, "--properties", json.dumps(props), "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            self._check_source(name, node)
        except BaseException:
            self.stop()
            raise
        self.started = time.monotonic()
        threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _check_source(self, name, node):
        end = time.monotonic() + LINK_TIMEOUT
        while time.monotonic() < end:
            if self.process.poll() is not None:  # o app fechou nesse meio-tempo
                raise AppNotRunning(self.app)
            linked = sources(dump(), name)
            if linked - {node}:
                raise AudioError("o PipeWire ligou a captura a outra origem; encerrei")
            if linked:
                return
            time.sleep(0.05)
        raise AudioError("o PipeWire não ligou a captura ao app")

    def _read(self, process):
        rest = b""
        while data := process.stdout.read1(65536):
            data = rest + data
            whole = len(data) - len(data) % 4
            rest = data[whole:]
            if whole:
                self._samples(np.frombuffer(data[max(0, whole - KEEP * 4):whole], np.float32))
        process.wait()
        if process is self.process:  # o app parou de tocar ou trocou de saída: quem usa recomeça já
            self.started = self.last_t = 0.0

    def stop(self):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
