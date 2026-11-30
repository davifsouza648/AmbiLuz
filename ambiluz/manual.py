"""Controle manual de cada lâmpada pelo menu: cor, luz branca, brilho e liga/desliga.

Cada lâmpada tem a própria thread, para uma lâmpada desligada no interruptor não
travar as outras. Só o pedido mais recente é enviado: arrastar o brilho ou a roda de
cores gera dezenas de pedidos por segundo e a lâmpada recebe só o último.

Lâmpadas Tuya aceitam poucas conexões locais ao mesmo tempo. Por isso, se a lâmpada
está com a sincronização com o vídeo, o controle manual usa a conexão dela (e, se a
lâmpada deixou de seguir o vídeo, pega essa conexão para si). Fora disso abre a própria
e a fecha depois de alguns segundos sem uso (o app Smart Life e o Google Home continuam
funcionando).
"""
from __future__ import annotations

import threading
import time

from .bulb import make_light

IDLE_CLOSE = 15.0   # s sem comandos até fechar a conexão própria
MIN_GAP = 0.08      # s entre comandos para a mesma lâmpada


def apply(bulb, action):
    kind = action[0]
    if kind == "colour":
        bulb.set_colour(*action[1:])
    elif kind == "white":
        bulb.set_white(*action[1:])
    elif kind == "power":
        bulb.set_power(action[1])
    bulb.drain()


class ManualLight(threading.Thread):
    def __init__(self, light_id, info, control):
        super().__init__(daemon=True)
        self.id = light_id
        self.info = info
        self.name = info.get("name", light_id)
        self.control = control
        self.cond = threading.Condition()
        self.pending = None
        self.want_state = False        # ler o estado atual (para o cartão do menu)
        self.lock = threading.Lock()   # um comando por vez; release() espera o atual terminar
        self.own = None                # conexão própria (fora da sincronização)
        self.last_used = 0.0

    def submit(self, action):
        with self.cond:
            self.pending = action
            self.cond.notify()

    def request_state(self):
        with self.cond:
            self.want_state = True
            self.cond.notify()

    def release(self):
        """Fecha a conexão própria (a sincronização vai abrir a dela)."""
        with self.lock:
            self._close()

    def _close(self):
        if self.own:
            self.own.close()
            self.own = None

    def run(self):
        while True:
            with self.cond:
                if self.pending is None and not self.want_state:
                    self.cond.wait(IDLE_CLOSE if self.own else None)
                action, self.pending = self.pending, None
                # um comando pendente tem prioridade; a leitura fica para depois dele
                read = self.want_state and action is None
                if read:
                    self.want_state = False
            if read:
                self._locked(self._read)
            elif action is not None:
                self.control.wait_hold()
                t0 = time.monotonic()
                self._locked(lambda: self._send(action))
                dt = time.monotonic() - t0
                if dt < MIN_GAP:
                    time.sleep(MIN_GAP - dt)
            else:  # tempo sem uso: libera a lâmpada
                with self.lock:
                    if self.own and time.monotonic() - self.last_used >= IDLE_CLOSE - 0.5:
                        self._close()

    def _locked(self, fn):
        with self.lock:
            try:
                fn()
                self.control.on_result(self.id, None)
            except Exception as e:
                self._close()
                self.control.on_result(self.id, e)
            self.last_used = time.monotonic()

    def _bulb(self):
        """Conexão para mandar comandos, ou None se o vídeo está mandando nesta lâmpada."""
        runner = self.control.runner()
        if runner:
            l, managed = runner.light(self.id)
            if managed and not self.control.follows(self.id):
                b = runner.remove_light(self.id)  # deixou de seguir o vídeo: fica com a conexão
                if b is not None:
                    self._close()
                    self.own = b
            elif l:
                self._close()
                return None if runner.watching else l.bulb
            elif managed:  # a sincronização está tentando conectar nela
                raise ConnectionError(f"{self.name} ainda não respondeu")
        if self.own is None:
            b = make_light(self.id, self.info)
            b.connect(attempts=1)
            self.own = b
            if (b.ip, b.version) != (self.info.get("ip"), self.info.get("version")):
                self.control.on_learned(self.id, b.ip, b.version)
        return self.own

    def _read(self):
        bulb = self._bulb()
        if bulb is not None:
            self.control.on_state(self.id, bulb.state(), None)

    def _send(self, action):
        bulb = self._bulb()
        if bulb is None:
            return
        try:
            apply(bulb, action)
        except Exception:
            if bulb is not self.own:
                raise
            # a conexão pode ter caído enquanto estava parada: tenta mais uma vez
            self._close()
            apply(self._bulb(), action)
        self.control.on_state(self.id, None, action)


class ManualControl:
    def __init__(self, runner, follows, on_result, on_state, on_learned):
        """runner(): AmbiRunner ativo ou None. follows(id): a lâmpada segue o vídeo?
        Os callbacks vêm da thread de cada lâmpada:
        on_result(id, erro ou None); on_state(id, estado lido ou None, ação enviada ou None);
        on_learned(id, ip, versão) quando a lâmpada foi achada em outro IP."""
        self.runner = runner
        self.follows = follows
        self.on_result = on_result
        self.on_state = on_state
        self.on_learned = on_learned
        self.workers: dict[str, ManualLight] = {}
        self.holds: list[threading.Event] = []
        self.lock = threading.Lock()

    def _worker(self, lid, info):
        with self.lock:
            w = self.workers.get(lid)
            if w is None:
                w = self.workers[lid] = ManualLight(lid, info, self)
                w.start()
            else:
                w.info = info  # o IP pode ter mudado
                w.name = info.get("name", lid)
            return w

    def send(self, lid, info, action):
        self._worker(lid, info).submit(action)

    def read_state(self, lights: dict):
        for lid, info in lights.items():
            self._worker(lid, info).request_state()

    def release(self, lid=None):
        for k, w in list(self.workers.items()):
            if lid is None or k == lid:
                w.release()

    def hold_until(self, event: threading.Event):
        """Os próximos comandos esperam este evento (o vídeo ou a música largar a lâmpada)."""
        self.holds = [h for h in self.holds if not h.is_set()] + [event]

    def wait_hold(self):
        for h in list(self.holds):
            h.wait(timeout=8)
