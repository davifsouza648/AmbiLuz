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
from ambiluz.ui_qt import panel  # noqa: E402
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
    a.panel.show()
    qt.processEvents()
    yield a
    a.closing = True
    a.panel.hide()
    a.tray.hide()


def click(widget, pos=None):
    pos = QPointF(pos or widget.rect().center())
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(widget, QMouseEvent(kind, pos, widget.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                                   Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def test_cartoes_escolha_e_ligar(app):
    w = app.panel
    assert list(w.cards.items) == ["a", "b"] and w.header.text() == "Teto · Sala"
    click(w.cards.items["b"], QPoint(60, 70))
    assert app.ctl.selected == "b" and w.header.text() == "TV · Sala"
    assert [c.isChecked() for c in w.cards.items.values()] == [False, True]
    click(w.cards.items["a"].button)
    assert app.sent[-1] == ("a", ("power", False)) and app.ctl.selected == "a"


def test_desenha_tudo_sem_erro(app, capfd):
    w = app.panel
    app.ctl.live["b"] = {"on": False}
    app.tick()
    for tab in (0, 1, 2):
        w.tabs.setCurrentIndex(tab)
        assert not w.grab().isNull()
    # o miolo da roda é desenhado: vermelho à direita, na tela de verdade
    w.tabs.setCurrentIndex(0)
    img, c = w.wheel.grab().toImage(), w.wheel._center()
    assert img.pixelColor(int(c.x()) + 74, int(c.y())).red() > 240
    assert "Traceback" not in capfd.readouterr().err


def test_roda_de_cores_brancos_e_brilho(app):
    w = app.panel
    w.tabs.setCurrentIndex(0)
    click(w.wheel, w.wheel._center() + QPointF(70, 0))
    lid, (kind, h, s, v) = app.sent[-1]
    assert (lid, kind) == ("a", "colour") and s > 0.85
    assert w.header.text() == "Vermelho" and w.wheel.mark[0] == 0
    n = len(app.sent)
    click(w.wheel, QPointF(2, 2))               # canto, fora da roda
    assert len(app.sent) == n
    w.whites.rows[4000].click()
    assert app.sent[-1][1][0] == "white" and app.sent[-1][1][2] == 4000 and w.wheel.mark is None
    w.level.setValue(35)
    assert app.sent[-1][1] == ("white", 0.35, 4000)


def test_atualizar_a_tela_nao_manda_comando(app):
    app.ctl.live["a"] = {"on": True, "mode": "white", "kelvin": 6500, "v": 0.2}
    for _ in range(3):
        app.tick()
    assert app.sent == []


def test_chaves_de_video_e_spotify(app, monkeypatch):
    w = app.panel
    w.follow.click()
    assert app.ctl.mode() == "video" and w.level.accessibleName() == "Brilho no vídeo"
    w.follow.click()
    assert app.ctl.mode() == "fixed" and not w.follow.isChecked()
    monkeypatch.setattr(app.ctl, "_drive", lambda lid: None)
    w.music.click()
    assert app.ctl.mode() == "music" and w.music.isChecked()


def test_aba_de_presets(app, monkeypatch):
    monkeypatch.setattr(app.ctl, "_drive", lambda lid: None)
    w = app.panel
    w.tabs.setCurrentIndex(2)
    w.presets.tiles["oceano"].click()
    assert app.ctl.controls()["preset"] == "oceano" and w.presets.tiles["oceano"].isChecked()
    assert w.presets.timer.isActive() and w.level.accessibleName() == "Brilho do preset"
    w.presets.tiles["lava"].click()
    assert [k for k, t in w.presets.tiles.items() if t.isChecked()] == ["lava"]
    w.tabs.setCurrentIndex(0)
    assert not w.presets.timer.isActive()   # fora da vista, não gasta nada
    click(w.cards.items["b"], QPoint(60, 70))
    assert not any(t.isChecked() for t in w.presets.tiles.values())
    click(w.cards.items["a"], QPoint(60, 70))
    assert w.tabs.currentIndex() == 2       # volta na aba do que a lâmpada está fazendo
    w.presets.tiles["lava"].click()         # clicar no ligado desliga
    assert app.ctl.mode() == "fixed" and not w.presets.tiles["lava"].isChecked()


def test_botoes_e_menus(app, monkeypatch):
    calls = []
    for name in ("search", "toggle_all", "retry_capture", "identify"):
        monkeypatch.setattr(app.ctl, name, lambda *a, n=name: calls.append((n, a)))
    # refaz o painel com os métodos trocados
    w = ui.Panel(app.ctl, lambda: calls.append(("conta", ())), lambda: None)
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


def test_clicar_e_arrastar_o_brilho(app):
    w = app.panel.level
    a, b = w._span()
    click(w, QPointF(b + 5, 17))
    assert w.value() == 100 and app.sent[-1][1][1] == 1.0
    click(w, QPointF(a, 17))
    assert w.value() == 1 and not w.isSliderDown()


def test_fecha_ao_perder_o_foco_menos_com_submenu(app, monkeypatch):
    w = app.panel
    monkeypatch.setattr(w, "isActiveWindow", lambda: False)
    monkeypatch.setattr(w, "hides", lambda: True)
    popup = [object()]
    monkeypatch.setattr(panel.QApplication, "activePopupWidget", lambda: popup[0])
    w._hide_if_left()
    assert w.isVisible()
    popup[0] = None
    w._hide_if_left()
    assert not w.isVisible() and w.just_hidden()
    app._tray_clicked(ui.QSystemTrayIcon.ActivationReason.Trigger)   # o mesmo clique que tirou o foco
    assert not w.isVisible()
    w.hidden_at -= 1
    app._tray_clicked(ui.QSystemTrayIcon.ActivationReason.Trigger)
    assert w.isVisible()
    app._tray_clicked(ui.QSystemTrayIcon.ActivationReason.Trigger)
    assert not w.isVisible()


def test_painel_acompanha_o_conteudo(app, qt):
    qt.processEvents()
    tall, width = app.panel.height(), app.panel.width()
    config.update_light("a", name="Um nome de lâmpada comprido demais para caber em qualquer lugar do painel")
    app.ctl.cfg = config.load()
    app.panel.refresh()
    qt.processEvents()
    assert app.panel.width() == width == panel.WIDTH + 2 * panel.SHADOW
    config.update(lights={})
    app.ctl.cfg = config.load()
    app.ctl.select(None)
    app.panel.refresh()
    qt.processEvents()
    assert app.panel.height() < tall - 200


def test_sem_lampada_oferece_a_conta(app, qt):
    config.update(lights={})
    app.ctl.cfg = config.load()
    app.ctl.select(None)
    app.panel.refresh()
    w = app.panel
    assert w.empty.isVisible() and w.enter.isVisible() and not w.lamp.isVisible() and not w.scroll.isVisible()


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


# ---------- posição do painel (kwin_popup.js com um KWin de mentira) ----------
@pytest.mark.parametrize("bar, cursor, expected", [
    # tela 1920x1080, painel 300x600 com sombra de 16: a borda visível fica a 4 da barra; a barra
    # flutuante é 10 maior que o espaço que reserva
    ("bottom", (1500, 1050), (1350, 1006 - 600 + 12)),
    ("bottom", (1910, 1050), (1920 - 300 + 12, 1006 - 600 + 12)),   # ícone no canto: não sai da tela
    ("bottom", (0, 400), (1920 - 300 + 12, 1006 - 600 + 12)),       # aberto pelo menu: canto da bandeja
    ("top", (1500, 10), (1350, 74 - 12)),
    ("left", (20, 700), (74 - 12, 400)),
    ("right", (1900, 700), (1846 - 300 + 12, 400)),
    ("hidden", (1500, 1075), (1350, 1080 - 600 + 12)),              # barra que se esconde
])
def test_painel_encosta_na_barra(qt, bar, cursor, expected):
    from pathlib import Path

    from PySide6.QtQml import QJSEngine
    area = {"bottom": (0, 0, 1920, 1016), "top": (0, 64, 1920, 1016), "left": (64, 0, 1856, 1080),
            "right": (0, 0, 1856, 1080), "hidden": (0, 0, 1920, 1080)}[bar]
    dock = {"bottom": (0, 1006, 1920, 74), "top": (0, 0, 1920, 74), "left": (0, 0, 74, 1080),
            "right": (1846, 0, 74, 1080), "hidden": (0, 1079, 1920, 74)}[bar]
    js = Path(ui.kwin.__file__).with_name("kwin_popup.js").read_text(encoding="utf-8")
    for k, v in {"APP": "app", "TITLE": "Painel", "SHADOW": 16}.items():
        js = js.replace(f"@{k}@", str(v))
    rect = "{x: %s, y: %s, width: %s, height: %s}"
    engine = QJSEngine()
    r = engine.evaluate("""
        var KWin = {PlacementArea: 0}, added, geometryChanged;
        var dock = {dock: true, frameGeometry: %s};
        var workspace = {stackingOrder: [dock], cursorPos: {x: %s, y: %s}, currentDesktop: 1, screenAt: function () { return {geometry: %s}; },
            clientArea: function () { return %s; }, windowAdded: {connect: function (f) { added = f; }}};
    """ % (rect % dock, *cursor, rect % (0, 0, 1920, 1080), rect % area) + js + """
        function win(app) { return {resourceClass: app, caption: "Painel", frameGeometry: %s,
                                    frameGeometryChanged: {connect: function (f) { geometryChanged = f; }}}; }
        var other = win("outro"), w = win("app");
        added(other); added(w);
        var first = [w.frameGeometry.x, w.frameGeometry.y];
        w.frameGeometry = {x: first[0], y: first[1], width: 300, height: 500};   // encolheu 100
        geometryChanged();
        [first[0], first[1], w.frameGeometry.y - first[1], other.frameGeometry.x, w.skipTaskbar].join()
    """ % (rect % (7, 7, 300, 600)))
    assert not r.isError(), r.toString()
    x, y, grew, other, skip = r.toString().split(",")
    assert (int(x), int(y)) == expected and other == "7" and skip == "true"
    assert int(grew) == {"bottom": 100, "hidden": 100, "top": 0}.get(bar, 50)   # continua encostado
