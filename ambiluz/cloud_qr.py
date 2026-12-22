"""Login na Tuya por QR code: busca as chaves locais (local_key) das lâmpadas sem conta de
desenvolvedor. O usuário informa o Código do Usuário do app Smart Life e escaneia um QR.

Usa o SDK oficial da Tuya para o Home Assistant (tuya-device-sharing-sdk). A nuvem só
serve para buscar chaves, nomes e cômodos: as lâmpadas são comandadas pela rede local e
continuam funcionando se a sessão cair.

Linha de comando: python -m ambiluz.cloud_qr CODIGO_DO_USUARIO [--png arquivo.png]
"""
from __future__ import annotations

import io
import logging
import os
import sys
import threading
import time

from . import config

# Registro público do Home Assistant. Se a Tuya bloquear para outros apps, dá para trocar
# pela variável de ambiente, ou usar o Access ID e Secret (cloud_key.py).
CLIENT_ID = os.environ.get("AMBILUZ_TUYA_CLIENT_ID") or "HA_3y9q4ak7g4ephrvke"
SCHEMA = "haauthorize"

POLL = 2.0          # s entre consultas enquanto o QR não é lido
QR_TIMEOUT = 180    # s até trocar o QR por um novo
MAX_QRS = 5         # QRs seguidos sem ninguém ler até desistir
CODE_PATH = "Eu → engrenagem → Conta e Segurança → Código do Usuário"

TOKEN_KEYS = ("t", "uid", "expire_time", "access_token", "refresh_token")

# Em DEBUG o SDK registra as respostas já descriptografadas, com as chaves. Em ERROR ele
# registra a URL da renovação do token quando a rede falha, com o refresh_token dentro.
logging.getLogger("tuya_sharing").setLevel(logging.CRITICAL)


class LoginError(RuntimeError):
    """Mensagem pronta para mostrar ao usuário, sem nenhum segredo."""


class BadUserCode(LoginError):
    pass


class QrExpired(LoginError):
    pass


class LoginCancelled(LoginError):
    pass


def _safe(what: str, e: Exception) -> LoginError:
    """Erro sem o texto original: exceções de rede trazem a URL, que contém tokens."""
    from requests import RequestException
    code = getattr(e, "error_code", None)
    if code is not None:
        return LoginError(f"{what}: a Tuya recusou o pedido ({code}). Se continuar, entre de novo com o QR code.")
    if isinstance(e, (RequestException, OSError)):
        return LoginError(f"{what}: sem conexão com a nuvem da Tuya ({type(e).__name__}).")
    return LoginError(f"{what}: resposta inesperada da Tuya ({type(e).__name__}).")


# ---------- login ----------
def start_login(user_code: str) -> tuple[str, str]:
    """(token, conteúdo do QR code) de um login novo."""
    from tuya_sharing import LoginControl
    user_code = user_code.strip()
    if not user_code:
        raise BadUserCode("Digite o Código do Usuário.")
    try:
        r = LoginControl().qr_code(CLIENT_ID, SCHEMA, user_code)
        if r.get("success"):
            token = r["result"]["qrcode"]
            return token, f"tuyaSmart--qrLogin?token={token}"
    except Exception as e:
        raise _safe("Não consegui gerar o QR code", e) from None
    if r.get("code") == "USERCODE_INCORRECT":
        raise BadUserCode(f"A Tuya não reconheceu este Código do Usuário. Confira no Smart Life: {CODE_PATH}.")
    raise LoginError(f"A Tuya não gerou o QR code ({r.get('code')}: {r.get('msg')}).")


def wait_login(token: str, user_code: str, cancel: threading.Event, timeout: float = QR_TIMEOUT,
               on_reply=None) -> dict:
    """Espera o QR ser lido e devolve a sessão, no formato de config.save_session().

    on_reply(código) recebe cada resposta diferente da Tuya enquanto espera (diagnóstico)."""
    from requests import RequestException
    from tuya_sharing import LoginControl
    login = LoginControl()
    end = time.monotonic() + timeout
    seen = set()
    while not cancel.is_set():
        try:
            ok, info = login.login_result(token, CLIENT_ID, user_code.strip())
        except (RequestException, ValueError):  # a rede oscilou: o QR continua valendo
            ok, info = False, {"code": "sem conexão"}
        if cancel.is_set():
            break
        if ok:
            try:
                return {"user_code": user_code.strip(), "terminal_id": info["terminal_id"],
                        "endpoint": info["endpoint"], "token": {k: info[k] for k in TOKEN_KEYS}}
            except KeyError as e:
                raise LoginError(f"A Tuya aceitou o login, mas a resposta veio sem {e}.") from None
        code = str(info.get("code"))
        if on_reply and code not in seen:
            seen.add(code)
            on_reply(code)
        if time.monotonic() >= end:
            raise QrExpired("O QR code expirou sem ser lido.")
        cancel.wait(min(POLL, max(0.0, end - time.monotonic())))
    raise LoginCancelled("Login cancelado.")


def login(user_code: str, show_qr, cancel: threading.Event, timeout: float = QR_TIMEOUT, on_reply=None) -> dict:
    """Login completo: show_qr(conteúdo do QR, segundos de validade) é chamado a cada QR novo."""
    for _ in range(MAX_QRS):
        token, text = start_login(user_code)
        if cancel.is_set():
            break
        show_qr(text, timeout)
        try:
            return wait_login(token, user_code, cancel, timeout, on_reply)
        except QrExpired:
            continue
    if cancel.is_set():
        raise LoginCancelled("Login cancelado.")
    raise QrExpired("Ninguém leu o QR code. Comece de novo quando estiver com o celular à mão.")


def qr_png(text: str, scale: int = 8) -> bytes:
    import segno
    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="png", scale=scale, border=4)
    return out.getvalue()


# ---------- dispositivos ----------
def _manager(session: dict):
    from tuya_sharing import Manager, SharingTokenListener

    class SaveToken(SharingTokenListener):
        def update_token(self, token_info):
            session["token"] = {k: token_info[k] for k in TOKEN_KEYS}
            config.update_session_token(session["terminal_id"], session["token"])

    m = Manager(CLIENT_ID, session["user_code"], session["terminal_id"], session["endpoint"],
                session["token"], SaveToken())
    # O SDK faz mais 4 consultas por aparelho, que só servem para comandar pela nuvem, e uma
    # falha em qualquer uma derruba a lista inteira.
    repo = m.device_repository
    repo.update_device_specification = lambda device: None
    repo.update_device_strategy_info = lambda device: None
    repo.update_device_report_type = lambda device: None
    return m


def fetch_devices(session: dict) -> list[dict]:
    """Dispositivos da conta: id, key, name, category, product_name e room (só das lâmpadas).

    O IP que vem da nuvem não é usado: o da rede local vem de discovery.scan_tuya()."""
    from .discovery import LIGHT_CATEGORIES
    try:
        m = _manager(session)
        m.update_device_cache()
        found = list(m.device_map.values())
    except Exception as e:
        raise _safe("Não consegui listar os dispositivos", e) from None
    devs = []
    for d in found:
        dev = {"id": d.id, "key": getattr(d, "local_key", "") or "", "name": getattr(d, "name", "") or "",
               "category": getattr(d, "category", "") or "", "product_name": getattr(d, "product_name", "") or ""}
        if dev["category"] in LIGHT_CATEGORIES:
            try:
                room = m.query_room_by_device(d.id)
                dev["room"] = room.name if room else ""
            except Exception as e:  # cômodo é só enfeite: fica o que já estava salvo
                print(f"[AmbiLuz] {_safe('não consegui ler um cômodo', e)}", flush=True)
        devs.append(dev)
    return devs


def refresh_devices(session: dict) -> list[dict]:
    """Baixa a lista e atualiza o devices.json. O que só existia lá (de outra conta ou do
    método antigo) continua: aquelas chaves ainda podem valer."""
    devs = fetch_devices(session)
    if not devs:
        raise LoginError("A conta não tem nenhum dispositivo. Coloque as lâmpadas no app Smart Life "
                         "com a mesma conta que leu o QR code.")
    ids = {d["id"] for d in devs}
    config.save_cloud_devices(devs + [d for d in config.load_cloud_devices() if d.get("id") not in ids])
    return devs


def link_account(session: dict) -> dict:
    """Guarda a sessão, baixa as chaves e procura as lâmpadas. Retorna o resumo da busca."""
    from . import discovery
    config.save_session(session)
    refresh_devices(session)
    return discovery.discover(use_cloud=False)


# ---------- linha de comando ----------
def terminal_qr(text: str) -> str:
    """QR com meio bloco por módulo, sempre preto no branco, em terminal claro ou escuro."""
    import segno
    rows = [[1 if m else 0 for m in row] for row in segno.make(text, error="m").matrix_iter(border=3)]
    if len(rows) % 2:
        rows.append([0] * len(rows[0]))
    chars = {(0, 0): " ", (1, 0): "▀", (0, 1): "▄", (1, 1): "█"}
    return "\n".join("\033[38;2;0;0;0;48;2;255;255;255m" + "".join(chars[c] for c in zip(a, b)) + "\033[0m"
                     for a, b in zip(rows[::2], rows[1::2]))


def main(argv):
    import argparse
    p = argparse.ArgumentParser(prog="python -m ambiluz.cloud_qr",
                                description="Busca as chaves das lâmpadas Tuya escaneando um QR code.")
    p.add_argument("codigo", help=f"Código do Usuário, no Smart Life: {CODE_PATH}")
    p.add_argument("--png", metavar="ARQUIVO", help="salva o QR code também como imagem")
    args = p.parse_args(argv)
    if args.png and os.path.exists(args.png):
        p.error(f"{args.png} já existe")

    def show(text, seconds):
        print(f"\n{terminal_qr(text)}\n\nNo Smart Life, toque no + ou no ícone de leitura (canto superior direito), "
              f"escaneie e confirme o login.\nVale por {int(seconds // 60)} minutos; depois aparece outro. "
              "Ctrl+C cancela.", flush=True)
        if args.png:
            with open(args.png, "wb") as f:
                f.write(qr_png(text))
            print(f"Imagem salva em {args.png}", flush=True)

    cancel = threading.Event()
    try:
        session = login(args.codigo, show, cancel, on_reply=lambda code: print(f"(esperando: {code})", flush=True))
        print("Login feito. Procurando as lâmpadas…", flush=True)
        report = link_account(session)
    except KeyboardInterrupt:
        cancel.set()
        print("\nCancelado.")
        return 1
    except LoginError as e:
        print(e)
        return 1
    finally:
        if args.png and os.path.exists(args.png):
            os.unlink(args.png)  # é um convite de login: não fica para trás
    lights = config.load()["lights"]
    print(f"{len(lights)} lâmpada(s):")
    for lid, l in lights.items():
        room = f" · {l['room']}" if l.get("room") else ""
        print(f"  - {l['name']}{room} ({'na rede' if lid in report['online'] else 'não respondeu'})")
    if report["no_key"]:
        print(f"{len(report['no_key'])} aparelho(s) Tuya na rede sem chave: são de outra conta.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
