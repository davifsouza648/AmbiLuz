"""Assistente de configuração do AmbiLuz: encontra a lâmpada, obtém a chave local e testa."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import tinytuya

from ambiluz import config
from ambiluz.bulb import Bulb

DEVICES_JSON = config.DEVICES_PATH

B = "\033[1m"
G = "\033[32m"
Y = "\033[33m"
R = "\033[31m"
X = "\033[0m"


def ask(msg, default=""):
    v = input(f"{msg}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def scan():
    print(f"\n{B}1) Procurando lâmpadas Tuya/Elgin na rede (≈20s)…{X}")
    found = tinytuya.deviceScan(verbose=False, maxretry=25, color=False, poll=False)
    devs = [{"ip": ip, "id": d.get("gwId") or d.get("id"), "version": d.get("version")} for ip, d in found.items()]
    for i, d in enumerate(devs, 1):
        print(f"   {i}. ID {d['id']}  IP {d['ip']}  protocolo {d['version']}")
    if not devs:
        print(f"   {Y}Nada encontrado. Confira se o Mac está no mesmo Wi-Fi que a lâmpada e se ela está ligada.{X}")
    return devs


def keys_from_devices_json():
    if not DEVICES_JSON.exists():
        return {}
    try:
        data = json.loads(DEVICES_JSON.read_text())
        return {d["id"]: d for d in data if d.get("key")}
    except Exception:
        return {}


def run_wizard():
    print(f"""
{B}2) Obter a chave local pela nuvem Tuya (só precisa fazer uma vez){X}

  a. A lâmpada precisa estar no app {B}Smart Life{X} (não no Elgin Smart).
  b. Em {B}https://platform.tuya.com{X}: Cloud → Development → Create Cloud Project
     (Industry: Smart Home · Development Method: Smart Home · Data Center: {B}Western America{X}).
  c. No projeto: {B}Devices → Link App Account → Add App Account{X} e escaneie o QR
     code com o Smart Life (aba Eu → ícone de scan no canto superior).
  d. Na aba {B}Overview{X}, copie o {B}Access ID{X} e o {B}Access Secret{X}.
""")
    from ambiluz import cloud_key
    access_id = ask("Access ID (Client ID)")
    secret = ask("Access Secret (Client Secret)")
    if not (access_id and secret):
        return
    cfg = config.load()
    try:
        region, devs = cloud_key.fetch_devices(access_id, secret, cfg.get("device_id", ""))
    except Exception as e:
        print(f"   {R}{e}{X}")
        print("   Confira: Data Center do projeto, se a conta Smart Life foi vinculada (passo c)"
              " e se a lâmpada aparece na aba Devices do projeto.")
        return
    cloud_key.save_results(region, access_id, secret, devs)
    print(f"   {G}OK!{X} região {region}, {len(devs)} dispositivo(s) encontrados na conta.")


def test(cfg):
    print(f"\n{B}3) Testando a lâmpada…{X}")
    b = Bulb(cfg["device_id"], cfg["ip"], cfg["local_key"], cfg["version"])
    try:
        st = b.connect()
    except Exception as e:
        print(f"   {R}Falhou: {e}{X}")
        print("   Dicas: a chave muda toda vez que a lâmpada é pareada de novo; confira o IP;"
              " desligue a VPN se houver.")
        return False
    print(f"   {G}Conectado!{X} protocolo {b.version}, tipo {b.kind}, estado: {st.get('dps')}")
    cfg["version"] = b.version
    cfg["ip"] = b.ip
    b.enter_colour_mode()
    for name, h in [("vermelho", 0), ("verde", 120), ("azul", 240), ("roxo", 285)]:
        print(f"   → {name}")
        b.set_hsv(h, 1.0, 0.8)
        time.sleep(1.2)
    b.restore()
    b.close()
    return True


def main():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chdir(config.DATA_DIR)
    print(f"{B}=== AmbiLuz · configuração da lâmpada ==={X}")
    cfg = config.load()

    devs = scan()
    keys = keys_from_devices_json()

    if not keys:
        print(f"\n{Y}Ainda não tenho a chave local da lâmpada.{X}")
        choice = ask("Buscar a chave na nuvem Tuya agora (w) ou colar a chave manualmente (m)?", "w")
        if choice.lower().startswith("w"):
            run_wizard()
            keys = keys_from_devices_json()

    # escolher dispositivo
    candidates = [d for d in devs if d["id"] in keys] or devs
    chosen = None
    if len(candidates) == 1:
        chosen = candidates[0]
    elif candidates:
        for i, d in enumerate(candidates, 1):
            nm = keys.get(d["id"], {}).get("name", "")
            print(f"   {i}. {nm or d['id']}  ({d['ip']})")
        chosen = candidates[int(ask("Qual é a lâmpada da sala?", "1")) - 1]
    elif keys:
        lights = list(keys.values())
        for i, d in enumerate(lights, 1):
            print(f"   {i}. {d.get('name')}  ({d['id']})")
        d = lights[int(ask("Qual é a lâmpada da sala?", "1")) - 1]
        chosen = {"id": d["id"], "ip": d.get("ip") or "Auto", "version": d.get("version") or "auto"}

    cfg["device_id"] = ask("ID do dispositivo", (chosen or {}).get("id") or cfg["device_id"])
    cfg["ip"] = ask("IP da lâmpada", (chosen or {}).get("ip") or cfg["ip"])
    known = keys.get(cfg["device_id"], {}).get("key", "")
    cfg["local_key"] = ask("Chave local (local_key)", known or cfg["local_key"])
    cfg["version"] = (chosen or {}).get("version") or cfg["version"] or "auto"

    if not cfg["local_key"]:
        print(f"{R}Sem a chave local não dá para controlar a lâmpada pela rede.{X}")
        config.save(cfg)
        return

    config.save(cfg)
    if test(cfg):
        config.save(cfg)
        print(f"\n{G}{B}Pronto!{X} Abra o AmbiLuz (💡 na barra de menus) e escolha Ligar.")
    else:
        print(f"\nAs configurações foram salvas em {config.CONFIG_PATH}; você pode ajustar e rodar de novo.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
