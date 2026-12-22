"""A interface do Linux sem tela: janela, bandeja, conta e início automático."""
import os
import subprocess
import sys
import time

import pytest

if sys.platform == "darwin":
    pytest.skip("só no Linux", allow_module_level=True)
pytest.importorskip("gi")
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ambiluz import cloud_qr, config, controller  # noqa: E402
from ambiluz.platform.linux import autostart  # noqa: E402
from ambiluz.ui_qt import app as ui  # noqa: E402
from ambiluz.ui_qt.account import AccountDialog  # noqa: E402


@pytest.fixture(scope="session")
def qt():
    return QApplication.instance() or QApplication(["teste"])


def until(qt, cond, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qt.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def app(qt, monkeypatch):
    """O app com duas lâmpadas; os comandos ficam registrados em app.sent."""
    monkeypatch.setattr(controller, "prepare_capture", lambda retry=False: None)
    monkeypatch.setattr(controller.Controller, "_start_video", lambda self: None)
    lights = {i: {"type": "wiz", "name": n, "room": "Sala", "ip": "10.0.0.1"} for i, n in (("a", "Teto"), ("b", "TV"))}
    config.update(lights=lights)
    a = ui.App(qt, ui.Bridge())
    a.sent = []
    a.ctl.manual.send = lambda lid, info, action: a.sent.append((lid, action))
    a.ctl.manual.read_state = lambda lights: None
    a.window.show()
    yield a
    a.closing = True
    a.window.hide()
    a.tray.hide()


def click(widget, pos=None):
    pos = QPointF(pos or widget.rect().center())
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(widget, QMouseEvent(kind, pos, widget.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                                   Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def test_cartoes_escolha_e_ligar(app):
    w = app.window
    assert list(w.cards.items) == ["a", "b"] and w.name.text() == "Teto"
    click(w.cards.items["b"], QPoint(80, 20))
    assert app.ctl.selected == "b" and w.name.text() == "TV"
    assert [c.isChecked() for c in w.cards.items.values()] == [False, True]
    click(w.cards.items["a"].button)
    assert app.sent[-1] == ("a", ("power", False)) and app.ctl.selected == "a"


def test_desenha_tudo_sem_erro(app, capfd):
    w = app.window
    app.ctl.live["b"] = {"on": False}
    app.tick()
    for tab in (0, 1):
        w.tabs.setCurrentIndex(tab)
        assert not w.grab().isNull()
    # o miolo da roda é desenhado: vermelho à direita, na tela de verdade
    w.tabs.setCurrentIndex(0)
    img, c = w.wheel.grab().toImage(), w.wheel._center()
    assert img.pixelColor(int(c.x()) + 84, int(c.y())).red() > 240
    assert "Traceback" not in capfd.readouterr().err


def test_roda_de_cores_brancos_e_brilho(app):
    w = app.window
    w.tabs.setCurrentIndex(0)
    click(w.wheel, w.wheel._center() + QPointF(80, 0))
    lid, (kind, h, s, v) = app.sent[-1]
    assert (lid, kind) == ("a", "colour") and s > 0.85
    assert w.colour.text() == "Vermelho" and w.wheel.mark[0] == 0
    n = len(app.sent)
    click(w.wheel, QPointF(2, 2))               # canto, fora da roda
    assert len(app.sent) == n
    w.whites._pick(w.whites.item(2))
    assert app.sent[-1][1][0] == "white" and app.sent[-1][1][2] == 4000 and w.wheel.mark is None
    w.level.setValue(35)
    assert app.sent[-1][1] == ("white", 0.35, 4000) and w.percent.text() == "35%"


def test_atualizar_a_tela_nao_manda_comando(app):
    app.ctl.live["a"] = {"on": True, "mode": "white", "kelvin": 6500, "v": 0.2}
    for _ in range(3):
        app.tick()
    assert app.sent == []


def test_chaves_de_video_e_spotify(app, monkeypatch):
    w = app.window
    w.follow.click()
    assert app.ctl.mode() == "video" and w.level_label.text() == "Brilho no vídeo"
    w.follow.click()
    assert app.ctl.mode() == "fixed" and not w.follow.isChecked()
    monkeypatch.setattr(app.ctl, "_music_add", lambda lid: None)
    w.music.click()
    assert app.ctl.mode() == "music" and w.music.isChecked()


def test_botoes_e_menus(app, monkeypatch):
    calls = []
    for name in ("search", "toggle_all", "retry_capture", "identify"):
        monkeypatch.setattr(app.ctl, name, lambda *a, n=name: calls.append((n, a)))
    # refaz a janela com os métodos trocados
    w = ui.MainWindow(app.ctl, lambda: calls.append(("conta", ())), lambda: None)
    w.look.click()
    w.all.click()
    w.retry.click()
    w.search.trigger()
    w.enter.click()
    assert calls == [("search", ()), ("toggle_all", ()), ("retry_capture", ()), ("search", ()), ("conta", ())]
    w.positions["left"].trigger()
    assert config.load()["lights"]["a"]["position"] == "left"
    w.speeds["cinema"].trigger()
    w.sources["fullscreen"].trigger()
    assert config.load()["profile"] == "cinema" and config.load()["sources"]["fullscreen"] is True


def test_sem_lampada_oferece_a_conta(app, qt):
    config.update(lights={})
    app.ctl.cfg = config.load()
    app.ctl.select(None)
    app.window.refresh()
    w = app.window
    assert w.empty.isVisible() and w.enter.isVisible() and not w.panel.isVisible() and not w.scroll.isVisible()


def test_avisos_repetidos_abrem_uma_caixa_so(app):
    app.alert("AmbiLuz", "igual")
    app.alert("AmbiLuz", "igual")
    assert len(app.boxes) == 1
    app.boxes["igual"].done(0)
    assert app.boxes == {}


def test_post_roda_na_thread_da_interface(app, qt):
    import threading
    seen = []
    threading.Thread(target=lambda: app.post(lambda: seen.append(threading.current_thread()))).start()
    assert until(qt, lambda: seen) and seen == [threading.main_thread()]


def test_icones_da_bandeja_sao_diferentes(qt):
    text = QColor("white")
    images = [ui.tray_icon(k, (1, 0, 0), text).pixmap(64, 64).toImage()
              for k in ("idle", "waiting", "connecting", "video", "music", "warning")]
    assert all(a != b for i, a in enumerate(images) for b in images[i + 1:])


# ---------- conta ----------
def test_login_mostra_o_qr_e_entrega_a_sessao(qt, monkeypatch):
    import threading
    go = threading.Event()

    def login(code, show_qr, cancel, **k):
        show_qr("tuyaSmart--qrLogin?token=x", 180)
        go.wait(5)
        return {"user_code": code}
    monkeypatch.setattr(cloud_qr, "login", login)
    d, got = AccountDialog(), []
    d.linked.connect(got.append)
    d.show()
    d.code.setText(" abc ")
    d.start()
    assert until(qt, lambda: d.pages.currentIndex() == 1)
    assert not d.image.pixmap().isNull() and d.left.text().startswith("Novo código em 2:5")
    go.set()
    assert until(qt, lambda: got) and got == [{"user_code": "abc"}] and not d.isVisible()


def test_login_com_erro_e_cancelado(qt, monkeypatch):
    seen = []

    def bad(code, show_qr, cancel, **k):
        raise cloud_qr.BadUserCode("Código errado")
    monkeypatch.setattr(cloud_qr, "login", bad)
    d = AccountDialog()
    d.show()
    d.code.setText("x")
    d.start()
    assert until(qt, d.error.isVisible) and d.error.text() == "Código errado" and d.go.isEnabled()

    def slow(code, show_qr, cancel, **k):
        show_qr("t", 180)
        seen.append(cancel.wait(5))
        raise cloud_qr.LoginCancelled()
    monkeypatch.setattr(cloud_qr, "login", slow)
    d.start()
    assert until(qt, lambda: d.pages.currentIndex() == 1)
    d.reject()
    assert until(qt, lambda: seen) and seen == [True]
    qt.processEvents()
    assert not d.isVisible() and d.pages.currentIndex() == 0 and d.go.isEnabled()


# ---------- início automático ----------
def test_abrir_ao_iniciar(tmp_path, monkeypatch):
    """O atalho criado abre mesmo o programa, até num caminho cheio de caracteres especiais."""
    from gi.repository import GLib
    exe, out = tmp_path / "Área de trabalho/50% $x/ambiluz", tmp_path / "saida"
    exe.parent.mkdir(parents=True)
    exe.write_text(f'#!/bin/sh\nprintf "%s" "$*" > "{out}.tmp" && mv "{out}.tmp" "{out}"\n')
    exe.chmod(0o755)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("AMBILUZ_LAUNCHER", str(exe))
    assert not autostart.enabled()
    autostart.set_enabled(True)
    path = tmp_path / "autostart/local.ambiluz.app.desktop"
    key = GLib.KeyFile()
    key.load_from_file(str(path), GLib.KeyFileFlags.NONE)
    _, argv = GLib.shell_parse_argv(key.get_string("Desktop Entry", "Exec").replace("%%", "%"))
    subprocess.run(argv, check=True)
    assert argv[0] == str(exe) and out.read_text() == "--segundo-plano"
    autostart.set_enabled(False)
    autostart.set_enabled(False)
    assert not autostart.enabled()
