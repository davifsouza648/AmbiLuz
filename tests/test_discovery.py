import pytest

from ambiluz import cloud_key, cloud_qr, config, discovery

LAMP = {"id": "lamp1", "key": "k" * 16, "name": "Abajur", "category": "dj", "room": "Sala"}
SESSION = {"user_code": "abc", "terminal_id": "t1", "endpoint": "https://x", "token": {"access_token": "a"}}


@pytest.fixture(autouse=True)
def rede(monkeypatch):
    monkeypatch.setattr(discovery, "scan_wiz", lambda *a, **k: {})
    monkeypatch.setattr(discovery, "scan_tuya", lambda *a, **k: {})


@pytest.fixture
def nuvem(monkeypatch):
    """Registra qual método foi usado; erro["qr"] faz o QR falhar."""
    class Nuvem:
        used, qr_error = [], None
    n = Nuvem()
    n.used = []

    def qr(session):
        n.used.append("qr")
        if n.qr_error:
            raise n.qr_error
        return [LAMP]

    def key(*a, **k):
        n.used.append("access id")
        return "us", [LAMP]
    monkeypatch.setattr(cloud_qr, "refresh_devices", qr)
    monkeypatch.setattr(cloud_key, "fetch_devices", key)
    return n


def test_qr_tem_prioridade(nuvem):
    config.save_session(SESSION)
    config.save_cloud("id", "secret", "us")
    discovery.discover()
    assert nuvem.used == ["qr"]


def test_sem_qr_usa_access_id(nuvem):
    config.save_cloud("id", "secret", "us")
    discovery.discover()
    assert nuvem.used == ["access id"] and "lamp1" in config.load()["lights"]


def test_qr_com_falha_cai_no_access_id(nuvem):
    config.save_session(SESSION)
    config.save_cloud("id", "secret", "us")
    nuvem.qr_error = cloud_qr.LoginError("sessão caiu")
    assert discovery.discover()["cloud_error"] is None
    assert nuvem.used == ["qr", "access id"]


def test_sem_conta_usa_devices_json(nuvem):
    config.save_cloud_devices([LAMP])
    report = discovery.discover()
    assert nuvem.used == [] and report["new"] == ["Abajur"] and report["cloud_error"] is None


def test_sessao_caida_mantem_as_lampadas(nuvem):
    config.save_session(SESSION)
    config.save_cloud_devices([LAMP])
    nuvem.qr_error = cloud_qr.LoginError("sessão caiu")
    report = discovery.discover()
    assert report["cloud_error"] == "sessão caiu"
    assert config.load()["lights"]["lamp1"]["key"] == "k" * 16


def test_nome_e_comodo_editados_a_mao_ficam(nuvem):
    config.save_cloud_devices([LAMP])
    discovery.discover()
    config.update_light("lamp1", name="Meu nome", name_user=True, room="Quarto", room_user=True)
    discovery.discover()
    light = config.load()["lights"]["lamp1"]
    assert (light["name"], light["room"]) == ("Meu nome", "Quarto")
