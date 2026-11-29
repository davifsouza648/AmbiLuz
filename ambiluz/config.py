import json
import os
from pathlib import Path

# Pasta do código (dentro do AmbiLuz.app depois de instalado).
ROOT = Path(__file__).resolve().parent.parent
# Dados do usuário ficam fora do app, para sobreviverem a reinstalações.
DATA_DIR = Path(os.environ.get("AMBILUZ_DATA") or Path.home() / "Library/Application Support/AmbiLuz")
CONFIG_PATH = DATA_DIR / "config.json"
DEVICES_PATH = DATA_DIR / "devices.json"
CLOUD_PATH = DATA_DIR / "tinytuya.json"
LOG_PATH = Path.home() / "Library/Logs/AmbiLuz.log"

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
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text()))
        except ValueError:
            pass  # arquivo corrompido: segue com os padrões
    return cfg


def save(cfg: dict):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    os.chmod(tmp, 0o600)  # tem a chave local da lâmpada
    tmp.replace(CONFIG_PATH)


def update(**values):
    """Grava só estas chaves, sem sobrescrever o que o assistente salvou enquanto o app rodava."""
    cfg = load()
    cfg.update(values)
    save(cfg)


def is_configured(cfg: dict) -> bool:
    return bool(cfg.get("device_id") and cfg.get("local_key"))
