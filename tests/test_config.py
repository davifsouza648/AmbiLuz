import stat
from pathlib import Path

from ambiluz import config

SESSION = {"user_code": "abc", "terminal_id": "t1", "endpoint": "https://x",
           "token": {"access_token": "velho", "refresh_token": "r", "t": 1, "expire_time": 2, "uid": "u"}}


def test_sessao_vai_e_volta_com_permissao_restrita():
    config.save_session(SESSION)
    assert config.load_session() == SESSION
    assert stat.S_IMODE(config.SESSION_PATH.stat().st_mode) == 0o600


def test_sessao_ausente_ou_incompleta_vira_none():
    assert config.load_session() is None
    for ruim in ([], {}, {**SESSION, "token": {}}, {**SESSION, "endpoint": ""}):
        config.save_session(ruim)
        assert config.load_session() is None


def test_limpar_sessao_mesmo_sem_arquivo():
    config.clear_session()
    config.save_session(SESSION)
    config.clear_session()
    assert config.load_session() is None


def test_token_renovado_so_na_mesma_sessao():
    config.save_session(SESSION)
    novo = {**SESSION["token"], "access_token": "novo"}
    config.update_session_token("t1", novo)
    assert config.load_session()["token"]["access_token"] == "novo"
    config.update_session_token("outro-login", {**novo, "access_token": "atrasado"})
    assert config.load_session()["token"]["access_token"] == "novo"


def test_token_renovado_nao_recria_sessao_apagada():
    config.update_session_token("t1", SESSION["token"])
    assert not config.SESSION_PATH.exists()


def test_pastas_de_cada_sistema():
    home = Path("/casa/ana")
    assert config.default_paths("darwin", {}, home) == (
        home / "Library/Application Support/AmbiLuz", home / "Library/Logs/AmbiLuz.log")
    assert config.default_paths("linux", {}, home) == (
        home / ".config/ambiluz", home / ".local/state/ambiluz/ambiluz.log")
    env = {"XDG_CONFIG_HOME": "/cfg", "XDG_STATE_HOME": "relativo"}
    assert config.default_paths("linux", env, home) == (
        Path("/cfg/ambiluz"), home / ".local/state/ambiluz/ambiluz.log")
    assert config.default_paths("linux", {"AMBILUZ_DATA": "/tmp/x"}, home)[0] == Path("/tmp/x")
