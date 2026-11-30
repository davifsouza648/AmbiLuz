"""Controle local (LAN) de lâmpadas Tuya (Elgin Smart, Smart Life…) e o envio de cores."""
from __future__ import annotations

import threading
import time

import tinytuya

VERSIONS_TO_TRY = [3.5, 3.4, 3.3, 3.1]
KELVIN_MIN, KELVIN_MAX = 2700, 6500   # faixa de branco da maioria das lâmpadas Tuya


class Bulb:
    def __init__(self, device_id: str, ip: str, local_key: str, version="auto", name="a lâmpada"):
        self.device_id = device_id
        self.name = name
        self.ip = ip or "Auto"
        self.local_key = local_key
        self.version = version
        self.dev: tinytuya.BulbDevice | None = None
        self.kind = None          # "B" (DPs 20-24, mais comum) ou "A" (DPs 1-5)
        self.original = {}
        self.last_error = None
        self.lock = threading.RLock()  # um comando por vez na conexão

    # ---------- conexão ----------
    def _make(self, version):
        d = tinytuya.BulbDevice(self.device_id, self.ip, self.local_key,
                                connection_timeout=3, version=version,
                                connection_retry_limit=1, connection_retry_delay=1)
        d.set_socketPersistent(True)
        d.set_socketRetryLimit(1)
        d.set_socketTimeout(1.5)
        return d

    def connect(self, attempts: int = 3) -> dict:
        for i in range(attempts):
            try:
                return self._connect_once()
            except ConnectionError:
                if i == attempts - 1:
                    break
                time.sleep(2)
        if self.ip == "Auto":
            raise ConnectionError(self.last_error)
        # O roteador pode ter dado outro IP para a lâmpada: procura pelo ID na rede.
        saved_ip, self.ip = self.ip, "Auto"
        try:
            return self._connect_once()
        except ConnectionError:
            if self.ip == "Auto":
                self.ip = saved_ip
            raise

    def _discover(self):
        """Acha o IP (e o protocolo) da lâmpada pelo broadcast que ela manda na rede."""
        from .discovery import scan_tuya
        found = scan_tuya().get(self.device_id)
        if not found:
            self.last_error = f"Não achei {self.name} na rede. Ela está ligada e no mesmo Wi-Fi do Mac?"
            raise ConnectionError(self.last_error)
        self.ip = found["ip"]
        if str(self.version).lower() == "auto" and found.get("version"):
            self.version = float(found["version"])

    def _connect_once(self) -> dict:
        if self.ip == "Auto":
            self._discover()
        versions = VERSIONS_TO_TRY if str(self.version).lower() == "auto" else [float(self.version)]
        last = None
        for ver in versions:
            d = self._make(ver)
            st = d.status()
            if isinstance(st, dict) and "dps" in st:
                self.dev, self.version = d, ver
                self.ip = d.address or self.ip
                dps = st["dps"]
                self.kind = "B" if "24" in dps or "21" in dps else "A"
                if not self.original:  # reconexão no meio do filme não sobrescreve a luz original
                    self._remember(dps)
                self.last_error = None
                return st
            last = st
            try:
                d.close()
            except Exception:
                pass
        self.last_error = f"Não consegui falar com {self.name}: {last}"
        raise ConnectionError(self.last_error)

    def _remember(self, dps):
        keys = ["20", "21", "22", "23", "24", "25"] if self.kind == "B" else ["1", "2", "3", "4", "5", "6"]
        self.original = {k: dps[k] for k in keys if k in dps}

    def snapshot(self):
        """Guarda o estado atual (ex.: mudado pelo Google Home) para restaurar depois."""
        with self.lock:
            try:
                st = self.dev.status()
                if isinstance(st, dict) and "dps" in st:
                    self._remember(st["dps"])
            except Exception:
                pass

    def close(self):
        if self.dev:
            try:
                self.dev.close()
            except Exception:
                pass

    # ---------- comandos ----------
    def enter_colour_mode(self):
        with self.lock:
            self._enter_colour_mode()

    def _enter_colour_mode(self):
        if self.kind == "B":
            self.dev.set_multiple_values({"20": True, "21": "colour"}, nowait=True)
        else:
            self.dev.set_multiple_values({"1": True, "2": "colour"}, nowait=True)

    def set_power(self, on: bool):
        with self.lock:
            self.dev.set_value("20" if self.kind == "B" else "1", bool(on), nowait=True)

    # ---------- controle manual ----------
    def state(self) -> dict:
        """Estado atual: {on, mode: colour|white|scene, h, s, v, kelvin} (matiz do LED)."""
        with self.lock:
            st = self.dev.status()
        if not (isinstance(st, dict) and "dps" in st):
            raise ConnectionError(f"{self.name}: {st}")
        return self.parse(st["dps"])

    def parse(self, dps: dict) -> dict:
        b = self.kind == "B"
        power, mode, bright, temp, colour = ("20", "21", "22", "23", "24") if b else ("1", "2", "3", "4", "5")
        out = {"on": bool(dps.get(power, True)), "mode": dps.get(mode)}
        try:
            if out["mode"] == "white":
                hi = 1000 if b else 255  # o inverso de set_white
                out["v"] = min(1.0, int(dps.get(bright, hi)) / hi)
                t = int(dps.get(temp, 0)) / (1000 if b else 255)
                out["kelvin"] = int(KELVIN_MIN + t * (KELVIN_MAX - KELVIN_MIN))
            elif out["mode"] == "colour" and dps.get(colour):
                c = dps[colour]
                if b:
                    out.update(h=int(c[0:4], 16), s=int(c[4:8], 16) / 1000, v=int(c[8:12], 16) / 1000)
                else:
                    out.update(h=int(c[6:10], 16), s=int(c[10:12], 16) / 255, v=int(c[12:14], 16) / 255)
            else:
                out["mode"] = "scene"
        except (TypeError, ValueError):
            out["mode"] = "scene"
        return out

    def set_colour(self, h, s, v):
        """Acende já no modo colorido, com esta cor (um comando só)."""
        dp, val = self.payload(h, s, v)
        power, mode = ("20", "21") if self.kind == "B" else ("1", "2")
        with self.lock:
            self.dev.set_multiple_values({power: True, mode: "colour", dp: val}, nowait=True)

    def set_white(self, v, kelvin):
        """Luz branca: v de 0 a 1, kelvin de KELVIN_MIN (quente) a KELVIN_MAX (fria)."""
        t = max(0.0, min(1.0, (kelvin - KELVIN_MIN) / (KELVIN_MAX - KELVIN_MIN)))
        v = max(0.0, min(1.0, v))
        if self.kind == "B":
            data = {"20": True, "21": "white", "22": max(10, int(v * 1000)), "23": int(t * 1000)}
        else:
            data = {"1": True, "2": "white", "3": max(25, int(v * 255)), "4": int(t * 255)}
        with self.lock:
            self.dev.set_multiple_values(data, nowait=True)

    def payload(self, h: float, s: float, v: float) -> tuple[str, str]:
        h = int(round(h)) % 360
        s = max(0.0, min(1.0, s))
        v = max(0.0, min(1.0, v))
        if self.kind == "B":
            return "24", f"{h:04x}{int(s * 1000):04x}{max(10, int(v * 1000)):04x}"
        import colorsys
        r, g, b = (int(c * 255) for c in colorsys.hsv_to_rgb(h / 360, s, v))
        return "5", f"{r:02x}{g:02x}{b:02x}{h:04x}{int(s * 255):02x}{max(1, int(v * 255)):02x}"

    def set_hsv(self, h, s, v):
        dp, val = self.payload(h, s, v)
        with self.lock:
            r = self.dev.set_value(dp, val, nowait=True)
        if isinstance(r, dict) and r.get("Error"):
            raise ConnectionError(r.get("Error"))
        return r

    def drain(self):
        """Lê respostas pendentes para o buffer TCP da lâmpada não encher."""
        with self.lock:
            self._drain()

    def _drain(self):
        try:
            self.dev.set_socketTimeout(0.05)
            for _ in range(40):
                if self.dev.receive() is None:
                    break
        except Exception:
            pass
        finally:
            self.dev.set_socketTimeout(1.5)

    def restore(self):
        if self.dev and self.original:
            with self.lock:
                try:
                    self._restore()
                except Exception:
                    pass

    # dados de cada modo: mandar o dado de outro modo faria a lâmpada trocar de modo
    MODE_DATA = {"B": {"white": ["22", "23"], "colour": ["24"], "scene": ["25"]},
                 "A": {"white": ["3", "4"], "colour": ["5"], "scene": ["6"]}}

    def _restore(self):
        o = self.original
        power, mode = ("20", "21") if self.kind == "B" else ("1", "2")
        data = {k: o[k] for k in self.MODE_DATA[self.kind].get(o.get(mode), []) if k in o}
        if data:
            self.dev.set_multiple_values(data)
            time.sleep(0.15)
        last = {k: o[k] for k in (mode, power) if k in o}
        if last:
            self.dev.set_multiple_values(last)


class BulbSender(threading.Thread):
    """Envia sempre a cor mais recente; se a lâmpada estiver lenta, pula frames."""

    def __init__(self, bulb: Bulb, max_hz: float = 8.0):
        super().__init__(daemon=True)
        self.bulb = bulb
        self.interval = 1.0 / max_hz
        self.cond = threading.Condition()
        self.pending = None
        self.sent = None
        self.running = True
        self.errors = 0
        self.colour_mode = False
        self.white = None     # kelvin: manda luz branca (só o brilho de submit vale)
        self.want_on = True   # o runner pede para apagar em cenas escuras
        self.is_on = True

    def power(self, on: bool):
        with self.cond:
            self.want_on = on
            self.cond.notify()

    def submit(self, h, s, v):
        with self.cond:
            self.pending = (h, s, v)
            self.cond.notify()

    def reset(self):
        """Descarta a cor pendente e força reenviar a próxima."""
        with self.cond:
            self.pending = None
            self.sent = None

    def _changed(self, new):
        if self.sent is None:
            return True
        h0, s0, v0 = self.sent
        h1, s1, v1 = new
        dh = abs(((h1 - h0) + 180) % 360 - 180) * max(s0, s1)
        return dh > 2.0 or abs(s1 - s0) > 0.02 or abs(v1 - v0) > 0.015

    def run(self):
        last_drain = 0.0
        while self.running:
            with self.cond:
                while self.running and self.pending is None and self.want_on == self.is_on:
                    self.cond.wait(0.5)
                item, self.pending = self.pending, None
            if not self.running:
                break
            t0 = time.monotonic()
            try:
                with self.bulb.lock:  # não mexe na lâmpada se acabou de voltar para a luz normal
                    if not self.colour_mode:
                        continue
                    if self.want_on != self.is_on:
                        want = self.want_on
                        self.bulb.set_power(want)
                        self.is_on = want
                        self.sent = None  # ao reacender, manda a cor atual
                    if not self.is_on or item is None or not self._changed(item):
                        continue
                    if self.white:
                        self.bulb.set_white(item[2], self.white)
                    else:
                        self.bulb.set_hsv(*item)
                self.sent = item
                self.errors = 0
            except Exception as e:  # rede caiu, lâmpada reiniciou...
                self.errors += 1
                self.bulb.last_error = str(e)
                time.sleep(min(5, self.errors))
                try:
                    self.bulb.close()
                    self.bulb.connect()
                    if self.colour_mode and not self.white:
                        self.bulb.enter_colour_mode()
                        self.is_on = True  # enter_colour_mode acende; o loop apaga de novo se for o caso
                except Exception:
                    pass
            if t0 - last_drain > 1.0:
                self.bulb.drain()
                last_drain = t0
            dt = time.monotonic() - t0
            if dt < self.interval:
                time.sleep(self.interval - dt)

    def stop(self):
        self.running = False
        with self.cond:
            self.cond.notify()


def make_light(light_id: str, info: dict):
    """Cria o controlador certo para cada tipo de lâmpada da configuração."""
    if info.get("type") == "wiz":
        from .wiz import WizBulb
        return WizBulb(light_id.split(":", 1)[-1], info.get("ip") or "Auto", info.get("name", "WiZ"))
    return Bulb(light_id, info.get("ip") or "Auto", info.get("key", ""), info.get("version") or "auto",
                info.get("name", "a lâmpada"))
