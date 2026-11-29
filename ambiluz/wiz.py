"""Controle local de lâmpadas WiZ (UDP 38899, JSON, sem chave). Mesma interface de bulb.Bulb."""
from __future__ import annotations

import colorsys
import json
import socket
import threading

PORT = 38899


class WizBulb:
    def __init__(self, mac: str, ip: str, name: str = "WiZ"):
        self.mac = mac
        self.ip = ip or "Auto"
        self.name = name
        self.version = "wiz"
        self.kind = "wiz"
        self.original = {}
        self.last_error = None
        self.lock = threading.RLock()
        self.sock = None

    # ---------- rede ----------
    def _socket(self):
        if self.sock is None:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.settimeout(0.8)
        return self.sock

    def _call(self, method, params=None, wait=True):
        msg = json.dumps({"method": method, "params": params or {}}).encode()
        s = self._socket()
        for _ in range(3 if wait else 1):
            s.sendto(msg, (self.ip, PORT))
            if not wait:
                return None
            try:
                while True:
                    data, addr = s.recvfrom(2048)
                    if addr[0] == self.ip:
                        reply = json.loads(data)
                        if reply.get("method") == method:
                            return reply.get("result", reply)
            except (socket.timeout, ValueError):
                continue
        raise ConnectionError(f"{self.name} não respondeu")

    def _discover(self):
        from .discovery import scan_wiz
        found = scan_wiz().get(self.mac)
        if not found:
            raise ConnectionError(f"Não achei {self.name} na rede. Ela está ligada e no mesmo Wi-Fi do Mac?")
        self.ip = found["ip"]

    def connect(self, attempts: int = 2) -> dict:
        with self.lock:
            if self.ip == "Auto":
                self._discover()
            try:
                st = self._call("getPilot")
            except (ConnectionError, OSError):
                self._discover()  # pode ter mudado de IP
                st = self._call("getPilot")
            if not self.original:
                self.original = dict(st)
            self.last_error = None
            return {"dps": st}

    def snapshot(self):
        with self.lock:
            try:
                self.original = dict(self._call("getPilot"))
            except Exception:
                pass

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    # ---------- comandos ----------
    def enter_colour_mode(self):
        self.set_power(True)

    def set_power(self, on: bool):
        with self.lock:
            self._call("setState", {"state": bool(on)}, wait=False)

    def set_hsv(self, h, s, v):
        r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, max(0.0, min(1.0, s)), 1.0)
        dim = max(0.0, min(1.0, v)) * 100
        scale = 1.0
        if dim < 10:  # o mínimo do WiZ é 10%; abaixo disso escurece pelas cores
            scale, dim = max(0.15, dim / 10), 10
        params = {"r": int(r * 255 * scale), "g": int(g * 255 * scale), "b": int(b * 255 * scale),
                  "dimming": int(round(dim))}
        with self.lock:
            self._call("setPilot", params, wait=False)

    # ---------- controle manual ----------
    def state(self) -> dict:
        with self.lock:
            st = self._call("getPilot")
        out = {"on": bool(st.get("state", True)), "mode": "scene"}
        v = (st.get("dimming", 100) - 10) / 90
        if st.get("temp"):
            out.update(mode="white", kelvin=int(st["temp"]), v=v)
        elif "r" in st and not st.get("sceneId"):
            h, s, _ = colorsys.rgb_to_hsv(st["r"] / 255, st.get("g", 0) / 255, st.get("b", 0) / 255)
            out.update(mode="colour", h=h * 360, s=s, v=v)
        return out

    def set_colour(self, h, s, v):
        r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, max(0.0, min(1.0, s)), 1.0)
        with self.lock:
            self._call("setPilot", {"state": True, "r": int(r * 255), "g": int(g * 255), "b": int(b * 255),
                                    "dimming": int(round(10 + 90 * max(0.0, min(1.0, v))))}, wait=False)

    def set_white(self, v, kelvin):
        with self.lock:
            self._call("setPilot", {"state": True, "temp": int(max(2200, min(6500, kelvin))),
                                    "dimming": int(round(10 + 90 * max(0.0, min(1.0, v))))}, wait=False)

    def drain(self):
        pass

    def restore(self):
        o = self.original
        if not o:
            return
        keys = ("sceneId", "speed", "temp", "r", "g", "b", "c", "w", "dimming")
        params = {k: o[k] for k in keys if k in o}
        if params.get("sceneId"):  # cena: não mandar cor junto, senão sai da cena
            params = {k: params[k] for k in ("sceneId", "speed", "dimming") if k in params}
        with self.lock:
            try:
                if params:
                    self._call("setPilot", params, wait=False)
                self._call("setState", {"state": bool(o.get("state", True))}, wait=False)
            except OSError:
                pass
