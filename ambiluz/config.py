"""Configuração do AmbiLuz, guardada fora do app, para sobreviver a reinstalações:
~/Library/Application Support/AmbiLuz no macOS e ~/.config/ambiluz no Linux."""
import copy
import json
import os
import sys
import threading
from pathlib import Path


def default_paths(system=sys.platform, env=os.environ, home=None):
    """(pasta dos dados, arquivo de log) deste sistema. AMBILUZ_DATA troca a pasta dos dados."""
    home = home or Path.home()

    def xdg(var, default):  # a especificação manda ignorar caminhos relativos
        value = env.get(var, "")
        return Path(value) if value.startswith("/") else home / default
    if system == "darwin":
        data, log = home / "Library/Application Support/AmbiLuz", home / "Library/Logs/AmbiLuz.log"
    else:
        data = xdg("XDG_CONFIG_HOME", ".config") / "ambiluz"
        log = xdg("XDG_STATE_HOME", ".local/state") / "ambiluz/ambiluz.log"
    return Path(env.get("AMBILUZ_DATA") or data), log


DATA_DIR, LOG_PATH = default_paths()
CONFIG_PATH = DATA_DIR / "config.json"
DEVICES_PATH = DATA_DIR / "devices.json"   # lista da nuvem Tuya (tem as chaves locais)
CLOUD_PATH = DATA_DIR / "tinytuya.json"    # Access ID/Secret do projeto Tuya (método antigo)
SESSION_PATH = DATA_DIR / "tuya_session.json"  # login por QR code (tem os tokens da conta)

POSITIONS = {
    "full": "Tela inteira (cor principal)",
    "second": "Tela inteira (segunda cor)",
    "left": "Lado esquerdo da tela",
    "right": "Lado direito da tela",
    "top": "Parte de cima da tela",
    "bottom": "Parte de baixo da tela",
}

DEFAULTS = {
    # id -> {type: tuya|wiz, name, room, ip, key, version, enabled (segue o vídeo),
    #        music (reage à música), preset (chave em presets.PRESETS, ou None), position, manual (luz fixa), video_cap (brilho no vídeo),
    #        name_user/room_user (editados à mão)}
    "lights": {},
    "profile": "rapida",
    "brightness_mode": "adaptive",   # adaptive | screen | fixed
    "sources": {"stremio": True, "players": True, "browsers": True, "fullscreen": False},
    "dark_off": True,
    "selected": None,                # lâmpada escolhida no menu
}

# luz fixa de cada lâmpada (lights[id]["manual"]): mode colour|white, h (0-360, na tela), s, kelvin, v
MANUAL_DEFAULT = {"mode": "white", "h": 30.0, "s": 1.0, "kelvin": 2700, "v": 0.8}

_lock = threading.RLock()


# sempre UTF-8: o app aberto pelo Finder não tem locale, e o padrão seria ASCII
def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)  # tem chaves das lâmpadas
    tmp.replace(path)


def load() -> dict:
    with _lock:
        disk = _read(CONFIG_PATH, {})
        cfg = copy.deepcopy(DEFAULTS)
        cfg.update(disk)
        cfg["sources"] = {**DEFAULTS["sources"], **disk.get("sources", {})}
        cfg.pop("manual", None)  # da 2.1, quando a luz manual era uma só para todas
        for light in cfg["lights"].values():
            light["manual"] = {**MANUAL_DEFAULT, **light.get("manual", {})}
        if _migrate(cfg):
            save(cfg)
        return cfg


def _migrate(cfg) -> bool:
    changed = False
    # até a 2.2 havia uma intensidade máxima para todas, além do brilho de cada lâmpada no vídeo
    cap = cfg.pop("max_brightness", None)
    if cap is not None:
        changed = True
        if cap < 0.999:
            for light in cfg["lights"].values():
                light["video_cap"] = round(float(light.get("video_cap", 1.0)) * cap, 3)
    if cfg.pop("autostart", None) is not None:  # a sincronização agora liga sozinha
        changed = True
    # versão 1.x guardava uma lâmpada só, em device_id/local_key
    old = {k: cfg.pop(k) for k in ("device_id", "local_key", "ip", "version", "monitor",
                                   "restore_on_stop", "fps", "send_hz") if k in cfg}
    if not old:
        return changed
    if old.get("device_id") and old.get("local_key") and old["device_id"] not in cfg["lights"]:
        names = {d.get("id"): d.get("name") for d in load_cloud_devices()}
        cfg["lights"][old["device_id"]] = {
            "type": "tuya", "name": names.get(old["device_id"]) or "Lâmpada",
            "ip": old.get("ip", "Auto"), "key": old["local_key"], "version": old.get("version", "auto"),
            "enabled": True, "position": "full"}
    if cfg.get("profile") not in ("rapida", "cinema"):
        cfg["profile"] = "rapida"
    return True


def save(cfg: dict):
    with _lock:
        _write(CONFIG_PATH, cfg)


def update(**values):
    """Grava só estas chaves, relendo o resto do disco."""
    with _lock:
        cfg = load()
        cfg.update(values)
        save(cfg)
        return cfg


def update_light(light_id: str, **values):
    with _lock:
        cfg = load()
        if light_id in cfg["lights"]:
            cfg["lights"][light_id].update(values)
            save(cfg)
        return cfg


def enabled_lights(cfg: dict) -> dict:
    return {k: v for k, v in cfg["lights"].items() if v.get("enabled")}


def is_configured(cfg: dict) -> bool:
    return bool(enabled_lights(cfg))


# ---------- nuvem Tuya ----------
def load_cloud():
    c = _read(CLOUD_PATH, None)
    return c if c and c.get("apiKey") and c.get("apiSecret") else None


def save_cloud(access_id, secret, region):
    _write(CLOUD_PATH, {"apiKey": access_id, "apiSecret": secret, "apiRegion": region, "apiDeviceID": "scan"})


def load_session():
    """Sessão do login por QR code, ou None: {user_code, terminal_id, endpoint, token: {...}}."""
    s = _read(SESSION_PATH, None)
    ok = isinstance(s, dict) and isinstance(s.get("token"), dict) and s["token"].get("access_token")
    return s if ok and s.get("user_code") and s.get("endpoint") else None


def save_session(session: dict):
    with _lock:
        _write(SESSION_PATH, session)


def update_session_token(terminal_id: str, token: dict):
    """Grava o token renovado, se a sessão salva ainda for a mesma: uma busca antiga que termina
    depois de um login novo (ou de sair da conta) não pode desfazê-lo."""
    with _lock:
        session = load_session()
        if session and session.get("terminal_id") == terminal_id:
            session["token"] = dict(token)
            _write(SESSION_PATH, session)


def clear_session():
    with _lock:
        SESSION_PATH.unlink(missing_ok=True)


def load_cloud_devices() -> list:
    d = _read(DEVICES_PATH, [])
    return d if isinstance(d, list) else []


def save_cloud_devices(devs: list):
    _write(DEVICES_PATH, devs)
