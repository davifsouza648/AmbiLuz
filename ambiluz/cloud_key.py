"""Busca a chave local (local_key) da lâmpada na nuvem Tuya usando Access ID/Secret do projeto."""
from __future__ import annotations

import json
import sys
from pathlib import Path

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
            return reg, devs
        errors.append(f"{reg}: token ok, mas nenhum dispositivo ({devs})")
    raise RuntimeError("Não consegui listar os dispositivos:\n  " + "\n  ".join(map(str, errors)))


def save_results(region, access_id, secret, devs):
    root = config.ROOT
    (root / "devices.json").write_text(json.dumps(devs, indent=2, ensure_ascii=False))
    (root / "tinytuya.json").write_text(json.dumps(
        {"apiKey": access_id, "apiSecret": secret, "apiRegion": region, "apiDeviceID": "scan"}, indent=2))


def main(argv):
    if len(argv) < 2:
        print("uso: python -m ambiluz.cloud_key ACCESS_ID ACCESS_SECRET [REGIAO]")
        return 2
    access_id, secret = argv[0].strip(), argv[1].strip()
    cfg = config.load()
    try:
        region, devs = fetch_devices(access_id, secret, cfg.get("device_id", ""), argv[2] if len(argv) > 2 else None)
    except RuntimeError as e:
        print(e)
        return 1
    save_results(region, access_id, secret, devs)
    print(f"Região: {region} · {len(devs)} dispositivo(s)")
    for d in devs:
        print(f"  - {d.get('name')!r} id={d.get('id')} key={'sim' if d.get('key') else 'não'}")
    match = next((d for d in devs if d.get("id") == cfg.get("device_id")), None)
    if match is None and len(devs) == 1:
        match = devs[0]
    if match and match.get("key"):
        cfg["device_id"] = match["id"]
        cfg["local_key"] = match["key"]
        config.save(cfg)
        print(f"Chave local salva em config.json para {match.get('name')!r}.")
    else:
        print("A lâmpada da rede não apareceu nessa conta. Ela foi adicionada no app Smart Life vinculado?")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
