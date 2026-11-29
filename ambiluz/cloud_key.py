"""Busca as chaves locais (local_key) das lâmpadas na nuvem Tuya usando o Access ID/Secret do projeto.

Linha de comando: python -m ambiluz.cloud_key ACCESS_ID ACCESS_SECRET [REGIAO]
"""
from __future__ import annotations

import sys

import tinytuya

from . import config

# Brasil normalmente fica em "us" (Western America); os outros são tentados se falhar.
REGIONS = ["us", "ue", "eu", "we", "in", "sg", "cn"]


def fetch_devices(access_id: str, secret: str, device_id: str = "", region: str | None = None):
    """Retorna (region, lista_de_dispositivos) ou lança RuntimeError com o motivo."""
    errors = []
    for reg in ([region] if region else REGIONS):
        c = tinytuya.Cloud(apiRegion=reg, apiKey=access_id, apiSecret=secret,
                           apiDeviceID=device_id or None, configFile="/dev/null")
        if c.error or not c.token:
            errors.append(f"{reg}: {c.error}")
            continue
        devs = c.getdevices()
        if isinstance(devs, list) and devs:
            rooms = fetch_rooms(c, devs)
            for d in devs:
                d["room"] = rooms.get(d.get("id"), "")
            return reg, devs
        errors.append(f"{reg}: token ok, mas nenhum dispositivo ({devs})")
    raise RuntimeError("Não consegui listar os dispositivos:\n  " + "\n  ".join(map(str, errors)))


def fetch_rooms(c, devs) -> dict:
    """{device_id: nome do cômodo} das casas do app Smart Life. Vazio se a API não deixar."""
    rooms = {}
    try:
        info = c.cloudrequest(f"/v1.0/devices/{devs[0]['id']}").get("result") or {}
        homes = [h.get("home_id") for h in
                 (c.cloudrequest(f"/v1.0/users/{info.get('uid')}/homes").get("result") or [])]
        homes = [h for h in homes if h] or [info.get("owner_id")]
        for home in filter(None, homes):
            for room in (c.cloudrequest(f"/v1.0/homes/{home}/rooms").get("result") or {}).get("rooms", []):
                devices = c.cloudrequest(f"/v1.0/homes/{home}/rooms/{room['room_id']}/devices").get("result")
                for d in devices or []:
                    rooms[d.get("id")] = room.get("name", "")
    except Exception as e:  # cômodo é só enfeite: nunca atrapalha achar as lâmpadas
        print(f"[AmbiLuz] não consegui ler os cômodos: {e!r}", flush=True)
    return rooms


def link_account(access_id: str, secret: str) -> dict:
    """Valida a conta, guarda as credenciais e procura as lâmpadas. Retorna o resumo da busca."""
    from . import discovery
    region, devs = fetch_devices(access_id.strip(), secret.strip())
    config.save_cloud(access_id.strip(), secret.strip(), region)
    config.save_cloud_devices(devs)
    report = discovery.discover(use_cloud=False)
    report["region"] = region
    return report


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    try:
        if len(argv) > 2:
            config.save_cloud(argv[0], argv[1], argv[2])
        report = link_account(argv[0], argv[1])
    except RuntimeError as e:
        print(e)
        return 1
    cfg = config.load()
    print(f"Região: {report['region']}")
    for lid, l in cfg["lights"].items():
        state = "na rede" if lid in report["online"] else "não respondeu"
        print(f"  - {l['name']!r} ({state}){' · ativada' if l.get('enabled') else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
