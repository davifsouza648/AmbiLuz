"""Procura lâmpadas RGB na rede local.

Tuya (Elgin Smart, Smart Life, Positivo, Nova Digital…): as lâmpadas anunciam o ID por
broadcast UDP, mas só aceitam comandos com a chave local, que vem da nuvem Tuya
(login por QR code em cloud_qr.py, ou Access ID e Secret em cloud_key.py).
WiZ (Philips WiZ e afins): respondem a broadcast na porta 38899 e não precisam de chave.
"""
from __future__ import annotations

import json
import socket
import threading
import time

from . import config

# categorias Tuya de iluminação com cor
LIGHT_CATEGORIES = {"dj", "dd", "fwd", "dc", "xdd", "gyd", "sxd", "fsd", "tyndj", "tgq", "mbd", "ykq"}
WIZ_PORT = 38899

_scan_lock = threading.Lock()
_tuya_cache = (0.0, {})


def scan_tuya(seconds: float = 8, max_age: float = 20) -> dict:
    """{device_id: {"ip", "version"}} das lâmpadas Tuya que responderam na rede."""
    global _tuya_cache
    with _scan_lock:  # duas varreduras ao mesmo tempo brigam pelas mesmas portas UDP
        when, found = _tuya_cache
        if time.monotonic() - when < max_age:
            return found
        from tinytuya import scanner
        try:
            raw = scanner.devices(verbose=False, scantime=seconds, color=False, poll=False)
        except Exception:
            raw = {}
        found = {}
        for ip, d in (raw or {}).items():
            dev_id = d.get("gwId") or d.get("id")
            if dev_id:
                found[dev_id] = {"ip": d.get("ip") or ip, "version": d.get("version")}
        _tuya_cache = (time.monotonic(), found)
        return found


def scan_wiz(seconds: float = 2.0) -> dict:
    """{mac: {"ip", "module"}} das lâmpadas WiZ com cor."""
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.3)
        msg = json.dumps({"method": "getSystemConfig", "params": {}}).encode()
        end = time.monotonic() + seconds
        next_send = 0.0
        while time.monotonic() < end:
            if time.monotonic() >= next_send:
                s.sendto(msg, ("255.255.255.255", WIZ_PORT))
                next_send = time.monotonic() + 0.7
            try:
                data, (ip, _) = s.recvfrom(2048)
            except socket.timeout:
                continue
            try:
                res = json.loads(data).get("result") or {}
            except ValueError:
                continue
            mac = res.get("mac")
            module = res.get("moduleName", "")
            if mac and ("RGB" in module.upper() or not module):
                found[mac] = {"ip": ip, "module": module}
    except OSError:
        pass
    finally:
        s.close()
    return found


def has_account() -> bool:
    """Alguma conta Tuya vinculada, por QR code ou por Access ID."""
    return bool(config.load_session() or config.load_cloud())


def fetch_cloud() -> list:
    """Baixa a lista de dispositivos (com as chaves) da nuvem Tuya e guarda em devices.json.

    Usa o login por QR code; sem ele, ou se ele falhar, o Access ID e Secret salvos. Sem
    nenhum dos dois, devolve []."""
    session, creds = config.load_session(), config.load_cloud()
    if session:
        from . import cloud_qr
        try:
            return cloud_qr.refresh_devices(session)
        except cloud_qr.LoginError:
            if not creds:
                raise
    if not creds:
        return []
    from . import cloud_key
    region, devs = cloud_key.fetch_devices(creds["apiKey"], creds["apiSecret"], region=creds.get("apiRegion"))
    config.save_cloud_devices(devs)
    return devs


def discover(use_cloud: bool = True) -> dict:
    """Atualiza config["lights"] com tudo o que achar. Retorna um resumo para mostrar ao usuário."""
    report = {"online": set(), "new": [], "no_key": [], "cloud_error": None}
    cloud_devs = []
    if use_cloud:
        try:
            cloud_devs = fetch_cloud()
        except Exception as e:
            report["cloud_error"] = str(e)
    if not cloud_devs:
        cloud_devs = config.load_cloud_devices()

    tuya = {}
    wiz = {}
    t = threading.Thread(target=lambda: wiz.update(scan_wiz()))
    t.start()
    tuya = scan_tuya(max_age=0)
    t.join()

    with config._lock:
        cfg = config.load()
        lights = cfg["lights"]
        known_ids = set(lights)
        cloud_ids = {d.get("id") for d in cloud_devs}
        for d in cloud_devs:
            dev_id = d.get("id")
            if not dev_id or not d.get("key") or d.get("category") not in LIGHT_CATEGORIES:
                continue
            light = lights.setdefault(dev_id, {"type": "tuya", "ip": "Auto", "version": "auto",
                                               "position": "full", "enabled": None})
            light["key"] = d["key"]
            if not light.get("name_user"):
                light["name"] = d.get("name") or light.get("name") or "Lâmpada"
            if not light.get("room_user") and "room" in d:
                light["room"] = d["room"]
        for dev_id, info in tuya.items():
            if dev_id in lights:
                lights[dev_id].update(ip=info["ip"], version=info["version"] or "auto")
                report["online"].add(dev_id)
            elif dev_id not in cloud_ids:  # Tuya sem chave (conta não vinculada)
                report["no_key"].append(info["ip"])
        for mac, info in wiz.items():
            lid = f"wiz:{mac}"
            light = lights.setdefault(lid, {"type": "wiz", "name": f"WiZ {mac[-4:].upper()}", "version": "wiz",
                                           "position": "full", "enabled": None})
            light["ip"] = info["ip"]
            report["online"].add(lid)
        for lid, light in lights.items():
            if light.get("enabled") is None:  # recém-descoberta: liga se respondeu na rede
                light["enabled"] = lid in report["online"]
            if lid not in known_ids:
                report["new"].append(light["name"])
        config.save(cfg)
    return report


def main() -> int:
    """python -m ambiluz.discovery: mostra as lâmpadas que respondem na rede, sem mudar nada."""
    wiz = {}
    t = threading.Thread(target=lambda: wiz.update(scan_wiz()))
    t.start()
    tuya = scan_tuya(max_age=0)
    t.join()
    lights = config.load()["lights"]
    keys = {d.get("id") for d in config.load_cloud_devices() if d.get("key")}
    for dev_id, info in tuya.items():
        name = (lights.get(dev_id) or {}).get("name") or f"Tuya {dev_id[:4]}…"
        key = "com chave" if dev_id in keys or (lights.get(dev_id) or {}).get("key") else "sem chave: entre na conta Tuya"
        print(f"  - {name}: {info['ip']}, protocolo {info['version']}, {key}")
    for mac, info in wiz.items():
        print(f"  - {(lights.get(f'wiz:{mac}') or {}).get('name') or 'WiZ ' + mac[-4:].upper()}: {info['ip']}, WiZ")
    if not tuya and not wiz:
        print("Nenhuma lâmpada respondeu. Elas estão ligadas no interruptor e na mesma rede?\n"
              "Se estiverem, o firewall pode estar bloqueando: o Tuya anuncia nas portas UDP 6666, 6667 e 7000.")
    return 0 if tuya or wiz else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
