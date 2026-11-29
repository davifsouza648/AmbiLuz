import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

DEFAULTS = {
    "device_id": "",
    "ip": "Auto",
    "local_key": "",
    "version": "auto",
    "profile": "cinema",
    "max_brightness": 1.0,
    "fps": 10,
    "send_hz": 8,
    "monitor": 1,
    "restore_on_stop": True,
    "autostart": False,
    "dark_off": True,
}


def load() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text()))
    return cfg


def save(cfg: dict):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))


def is_configured(cfg: dict) -> bool:
    return bool(cfg.get("device_id") and cfg.get("local_key"))
