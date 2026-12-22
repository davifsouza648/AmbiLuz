"""Servidor da Tuya de mentira, por baixo do SDK de verdade: responde às chamadas HTTP com a
mesma criptografia, para os testes passarem pelo código real da biblioteca."""
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import requests
from tuya_sharing import customerapi as api


class Response:
    ok, status_code, content = True, 200, b""

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class FakeTuya:
    GOOD_CODE = "abc123"

    def __init__(self):
        self.refresh_token = "refresh-1"
        self.access_token = "access-1"
        self.expire_time = 7200
        self.scan_after = 0        # quantas consultas até o QR ser "lido"
        self.qr_issued = 0
        self.polls = 0
        self.calls = []
        self.homes = [{"ownerId": 1, "name": "Casa"}]
        self.devices = []
        self.rooms = {}            # id do aparelho -> nome do cômodo
        self.fail = {}             # trecho do caminho -> exceção ou código de erro

    def request(self, session, method, url, params=None, json=None, headers=None, timeout=None, **_):
        u = urlparse(url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.calls.append(u.path)
        for part, problem in self.fail.items():
            if part in u.path:
                if isinstance(problem, Exception):
                    raise problem
                return Response({"success": False, "code": problem, "msg": "erro", "t": 1})
        if u.path.endswith("/qrcode/tokens"):
            if q.get("usercode") != self.GOOD_CODE:
                return Response({"success": False, "code": "USERCODE_INCORRECT", "msg": "User Code Incorrect"})
            self.qr_issued += 1
            return Response({"success": True, "result": {"qrcode": f"qr-{self.qr_issued}"}})
        if "/qrcode/tokens/" in u.path:
            self.polls += 1
            if self.polls <= self.scan_after:
                return Response({"success": False, "code": "ESPERANDO", "msg": "not yet"})
            return Response({"success": True, "t": int(time.time() * 1000), "result": {
                "uid": "u1", "expire_time": self.expire_time, "access_token": self.access_token,
                "refresh_token": self.refresh_token, "terminal_id": "term-1", "endpoint": "https://api.tuya.teste",
                "username": "fulano@exemplo.com"}})
        return self._encrypted(u.path, headers)

    def _encrypted(self, path, headers):
        rid = headers["X-requestId"]
        key = hashlib.md5((rid + self.refresh_token).encode()).hexdigest()
        secret = api._secret_generating(rid, "", key)
        if path.startswith("/v1.0/m/token/"):
            self.refresh_token, self.access_token = "refresh-2", "access-2"
            result = {"expireTime": 7200, "uid": "u1", "accessToken": "access-2", "refreshToken": "refresh-2"}
        elif path.endswith("/users/homes"):
            result = self.homes
        elif path.endswith("/home/devices"):
            result = self.devices
        elif path.endswith("/room"):
            name = self.rooms.get(path.split("/")[-2])
            result = {"id": 9, "name": name} if name else None
        else:
            raise AssertionError(f"chamada desnecessária à nuvem: {path}")
        out = {"success": True, "t": int(time.time() * 1000)}
        if result:
            raw = api._aes_gcm_encrypt(json.dumps(result), secret)
            # o SDK junta dois base64; o servidor manda um só
            import base64
            nonce, body = base64.b64decode(raw[:16]), base64.b64decode(raw[16:])
            out["result"] = base64.b64encode(nonce + body).decode()
        return Response(out)


def install(monkeypatch) -> FakeTuya:
    server = FakeTuya()
    monkeypatch.setattr(requests.Session, "request", lambda self, *a, **k: server.request(self, *a, **k))
    return server


def device(dev_id="lamp1", name="Abajur", category="dj", key="k" * 16, **extra):
    return {"id": dev_id, "name": name, "local_key": key, "category": category, "product_name": "Smart Bulb",
            "ip": "200.1.2.3", "online": True, "status": [{"code": "switch_led", "value": True}], **extra}
