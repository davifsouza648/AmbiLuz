import logging
import threading

import pytest
import requests

import fake_tuya
from ambiluz import cloud_qr, config, discovery

CODE = fake_tuya.FakeTuya.GOOD_CODE


@pytest.fixture
def tuya(monkeypatch):
    monkeypatch.setattr(cloud_qr, "POLL", 0.01)
    monkeypatch.setattr(discovery, "scan_wiz", lambda *a, **k: {})
    monkeypatch.setattr(discovery, "scan_tuya", lambda *a, **k: {"lamp1": {"ip": "192.168.0.50", "version": "3.3"}})
    server = fake_tuya.install(monkeypatch)
    server.devices = [fake_tuya.device(), fake_tuya.device("tv1", "TV", "infrared_tv", key="t" * 16)]
    server.rooms = {"lamp1": "Sala"}
    return server


def session(**token):
    return {"user_code": CODE, "terminal_id": "term-1", "endpoint": "https://api.tuya.teste",
            "token": {"t": 9e12, "uid": "u1", "expire_time": 7200, "access_token": "access-1",
                      "refresh_token": "refresh-1", **token}}


# ---------- login ----------
def test_qr_no_formato_que_o_smart_life_le(tuya):
    token, text = cloud_qr.start_login(f"  {CODE} ")
    assert (token, text) == ("qr-1", "tuyaSmart--qrLogin?token=qr-1")


@pytest.mark.parametrize("code", ["errado", "", "   "])
def test_codigo_errado(tuya, code):
    with pytest.raises(cloud_qr.BadUserCode):
        cloud_qr.start_login(code)


def test_espera_ate_lerem_o_qr(tuya):
    tuya.scan_after = 3
    replies = []
    s = cloud_qr.wait_login("qr-1", CODE, threading.Event(), on_reply=replies.append)
    assert replies == ["ESPERANDO"]  # cada resposta diferente, uma vez só
    assert s["terminal_id"] == "term-1" and set(s["token"]) == set(cloud_qr.TOKEN_KEYS)
    assert "username" not in s  # não guarda o e-mail da conta


def test_rede_oscilando_nao_perde_o_qr(tuya):
    tuya.fail["/qrcode/tokens/"] = requests.ConnectionError("x")

    def volta(_):
        tuya.fail.clear()
    assert cloud_qr.wait_login("qr-1", CODE, threading.Event(), on_reply=volta)["user_code"] == CODE


def test_qr_expirado(tuya):
    tuya.scan_after = 10 ** 9
    with pytest.raises(cloud_qr.QrExpired):
        cloud_qr.wait_login("qr-1", CODE, threading.Event(), timeout=0.05)


def test_qr_expirado_gera_outro(tuya):
    tuya.scan_after = 10 ** 9
    shown = []

    def show(text, seconds):
        shown.append(text)
        if len(shown) == 2:
            tuya.scan_after = 0
    s = cloud_qr.login(CODE, show, threading.Event(), timeout=0.05)
    assert [t.rsplit("=")[-1] for t in shown] == ["qr-1", "qr-2"] and s["user_code"] == CODE


def test_desiste_se_ninguem_le(tuya):
    tuya.scan_after = 10 ** 9
    with pytest.raises(cloud_qr.QrExpired):
        cloud_qr.login(CODE, lambda *a: None, threading.Event(), timeout=0.01)
    assert tuya.qr_issued == cloud_qr.MAX_QRS


def test_cancelar(tuya):
    tuya.scan_after = 10 ** 9
    cancel = threading.Event()
    threading.Timer(0.05, cancel.set).start()
    with pytest.raises(cloud_qr.LoginCancelled):
        cloud_qr.login(CODE, lambda *a: None, cancel)
    assert config.load_session() is None


# ---------- dispositivos ----------
def test_conversao_dos_dispositivos(tuya):
    lamp, tv = cloud_qr.fetch_devices(session())
    assert lamp == {"id": "lamp1", "key": "k" * 16, "name": "Abajur", "category": "dj",
                    "product_name": "Smart Bulb", "room": "Sala"}
    assert "room" not in tv and "ip" not in lamp  # cômodo só das lâmpadas; o IP da nuvem não serve
    assert len(tuya.calls) == 3  # casas, aparelhos e um cômodo: nada por aparelho


def test_falha_no_comodo_nao_atrapalha(tuya):
    tuya.fail["/room"] = "ERRO"
    lamp = cloud_qr.fetch_devices(session())[0]
    assert lamp["key"] and "room" not in lamp


def test_token_vencido_e_renovado_e_salvo(tuya):
    velha = session(t=0, expire_time=0)
    config.save_session(velha)
    cloud_qr.fetch_devices(config.load_session())
    salvo = config.load_session()["token"]
    assert (salvo["access_token"], salvo["refresh_token"]) == ("access-2", "refresh-2")
    # a sessão renovada funciona na próxima vez, sem renovar de novo
    tuya.calls.clear()
    assert cloud_qr.fetch_devices(config.load_session())
    assert not any("/m/token/" in c for c in tuya.calls)


def test_erros_e_logs_sem_segredos(tuya, caplog, capsys):
    segredo = "refresh-SECRETO"
    tuya.fail["/"] = requests.ConnectionError(f"url: /v1.0/m/token/{segredo}")
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(cloud_qr.LoginError) as e:
            cloud_qr.fetch_devices(session(t=0, expire_time=0, refresh_token=segredo))
        with pytest.raises(cloud_qr.LoginError) as e2:
            cloud_qr.start_login(CODE)
    out = capsys.readouterr()
    assert segredo not in str(e.value) + str(e2.value) + caplog.text + out.out + out.err
    assert e.value.__suppress_context__


def test_vincular_conta(tuya):
    report = cloud_qr.link_account(session())
    light = config.load()["lights"]["lamp1"]
    assert report["online"] == {"lamp1"} and report["new"] == ["Abajur"]
    assert (light["name"], light["room"], light["ip"], light["enabled"]) == ("Abajur", "Sala", "192.168.0.50", True)
    assert light["key"] == "k" * 16 and config.load_session()
    assert "tv1" not in config.load()["lights"]


def test_conta_vazia_nao_apaga_as_chaves_salvas(tuya):
    config.save_cloud_devices([{"id": "antiga", "key": "x"}])
    tuya.devices = []
    with pytest.raises(cloud_qr.LoginError):
        cloud_qr.link_account(session())
    assert config.load_cloud_devices() == [{"id": "antiga", "key": "x"}]


def test_lista_nova_mantem_o_que_so_existia_na_antiga(tuya):
    config.save_cloud_devices([{"id": "antiga", "key": "x"}, {"id": "lamp1", "key": "chave-velha"}])
    cloud_qr.refresh_devices(session())
    keys = {d["id"]: d["key"] for d in config.load_cloud_devices()}
    assert keys["antiga"] == "x" and keys["lamp1"] == "k" * 16


# ---------- linha de comando ----------
def test_linha_de_comando_nao_mostra_chaves(tuya, capsys, tmp_path):
    png = tmp_path / "qr.png"
    assert cloud_qr.main([CODE, "--png", str(png)]) == 0
    out = capsys.readouterr().out
    assert "Abajur · Sala (na rede)" in out
    for segredo in ("k" * 16, "access-1", "refresh-1"):
        assert segredo not in out
    assert not png.exists()


def test_linha_de_comando_com_codigo_errado(tuya, capsys):
    assert cloud_qr.main(["errado"]) == 1
    assert "Código do Usuário" in capsys.readouterr().out
