"""AmbiLuz — ícone na barra de menus que deixa a lâmpada da cor do vídeo na tela."""
import plistlib
import subprocess
import threading
from pathlib import Path

import rumps

from ambiluz import config
from ambiluz.runner import AmbiRunner

IDLE = "💡"
WAITING = "💤"  # ligado, esperando Stremio ou YouTube em tela cheia
# nome no menu -> (perfil de cor, quadros/s analisados, comandos/s para a lâmpada)
SPEEDS = {"Rápida (pisca em cenas de ação)": ("rapida", 15, 15),
          "Suave (transições lentas)": ("cinema", 10, 8)}

# Instalado, o código fica em AmbiLuz.app/Contents/Resources/app
BUNDLE = config.ROOT.parents[2] if config.ROOT.parents[2].suffix == ".app" else None
SETUP_COMMAND = BUNDLE / "Contents/Resources/setup_bulb.command" if BUNDLE else config.ROOT / "setup_bulb.command"
LOGIN_AGENT = Path.home() / "Library/LaunchAgents/local.ambiluz.app.plist"


def hue_emoji(h, s, v):
    if v < 0.06:
        return "⚫"
    if s < 0.2:
        return "⚪"
    for limit, e in [(15, "🔴"), (45, "🟠"), (70, "🟡"), (165, "🟢"), (255, "🔵"), (320, "🟣"), (361, "🔴")]:
        if h < limit:
            return e
    return "⚪"


class AmbiLuzApp(rumps.App):
    def __init__(self):
        super().__init__("AmbiLuz", title=IDLE, quit_button=None)
        self._load_cfg()
        self.runner = None
        self.failed = None

        self.status_item = rumps.MenuItem("Desligado")
        self.toggle_item = rumps.MenuItem("Ligar", callback=self.toggle)

        self.speed_menu = rumps.MenuItem("Reação")
        for name in SPEEDS:
            it = rumps.MenuItem(name, callback=self.pick_speed)
            it.state = SPEEDS[name][0] == self.cfg["profile"]
            self.speed_menu.add(it)

        self.dark_item = rumps.MenuItem("Apagar em cenas escuras", callback=self.toggle_dark)
        self.dark_item.state = self.cfg.get("dark_off", True)

        self.login_item = rumps.MenuItem("Abrir e ligar ao iniciar o Mac",
                                         callback=self.toggle_login if BUNDLE else None)
        self.login_item.state = LOGIN_AGENT.exists()

        self.menu = [self.status_item, None, self.toggle_item, self.speed_menu, self.dark_item, None,
                     self.login_item, rumps.MenuItem("Configurar lâmpada…", callback=self.open_setup),
                     None, rumps.MenuItem("Sair", callback=self.quit_app)]
        rumps.Timer(self.refresh, 0.4).start()

        if self.cfg.get("autostart") and config.is_configured(self.cfg):
            self._autostart = rumps.Timer(self._auto_on, 1)
            self._autostart.start()

    def _load_cfg(self):
        """Relê do disco (o assistente pode ter trocado a lâmpada ou a chave)."""
        self.cfg = config.load()
        self.cfg.update(monitor=1, restore_on_stop=True, max_brightness=1.0)  # brilho vem da cena
        if self.cfg.get("profile") not in ("rapida", "cinema"):
            self.cfg["profile"] = "rapida"
        self._apply_speed_cfg(next(n for n, v in SPEEDS.items() if v[0] == self.cfg["profile"]))

    def _auto_on(self, timer):
        timer.stop()
        if not self.runner:
            self.toggle(None)

    # ---------- ligar / desligar ----------
    def toggle(self, _):
        if self.runner:
            self._stop_runner()
            return
        self._load_cfg()
        if not config.is_configured(self.cfg):
            if rumps.alert("AmbiLuz", "A lâmpada ainda não foi configurada.",
                           ok="Configurar agora", cancel="Depois"):
                self.open_setup(None)
            return
        self.toggle_item.title = "Desligar"
        self.title = "⏳"
        self.status_item.title = "Conectando à lâmpada…"
        self.runner = AmbiRunner(self.cfg)
        threading.Thread(target=self._start, args=(self.runner,), daemon=True).start()

    def _stop_runner(self):
        r, self.runner = self.runner, None
        threading.Thread(target=r.stop, daemon=True).start()
        self.toggle_item.title = "Ligar"
        self.title = IDLE
        self.status_item.title = "Desligado"

    def _start(self, runner):
        try:
            runner.start()
            if runner is not self.runner:  # desligaram enquanto conectava
                runner.stop()
                return
            config.update(ip=self.cfg["ip"], version=self.cfg["version"])  # o que funcionou
        except Exception as e:
            if runner is self.runner:
                self.failed = str(e)

    def refresh(self, _):
        if self.failed:
            self.failed = None
            self.runner = None
            self.toggle_item.title = "Ligar"
            self.title = IDLE
            self.status_item.title = "Desligado"
            rumps.alert("AmbiLuz", "Não consegui falar com a lâmpada.\n\n"
                        "Ela está ligada no interruptor e no mesmo Wi-Fi do Mac? Tente de novo.\n"
                        "Se ela foi pareada de novo no app, use Configurar lâmpada…")
            return
        r = self.runner
        if not (r and r.running):
            return
        if r.sender and r.sender.errors:
            self.title, status = "⚠️", "Lâmpada não responde, tentando de novo…"
        elif not r.watching:
            self.title, status = WAITING, "Esperando Stremio ou YouTube em tela cheia"
        elif r.drm_warning:
            self.title, status = "⚠️", f"{r.watching}: tela preta (vídeo protegido?)"
        elif r.dark:
            self.title, status = "🌑", f"{r.watching}: cena escura, lâmpada apagada"
        else:
            self.title, status = hue_emoji(*r.current), f"Sincronizando com {r.watching}"
        if self.status_item.title != status:
            self.status_item.title = status

    # ---------- opções ----------
    def _apply_speed_cfg(self, name):
        profile, fps, send_hz = SPEEDS[name]
        self.cfg.update(profile=profile, fps=fps, send_hz=send_hz)

    def pick_speed(self, item):
        for it in self.speed_menu.values():
            it.state = it is item
        self._apply_speed_cfg(item.title)
        config.update(profile=self.cfg["profile"], fps=self.cfg["fps"], send_hz=self.cfg["send_hz"])
        if self.runner:
            self.runner.set_speed(self.cfg["profile"], self.cfg["fps"], self.cfg["send_hz"])

    def toggle_dark(self, item):
        item.state = not item.state
        self.cfg["dark_off"] = bool(item.state)
        config.update(dark_off=self.cfg["dark_off"])

    def toggle_login(self, item):
        if LOGIN_AGENT.exists():
            LOGIN_AGENT.unlink()
            item.state = False
        else:
            LOGIN_AGENT.parent.mkdir(parents=True, exist_ok=True)
            with open(LOGIN_AGENT, "wb") as f:
                plistlib.dump({"Label": "local.ambiluz.app",
                               "ProgramArguments": ["/usr/bin/open", "-a", str(BUNDLE)],
                               "RunAtLoad": True}, f)
            item.state = True
        config.update(autostart=bool(item.state))

    def open_setup(self, _):
        if self.runner:  # o assistente testa a lâmpada; não brigar com ele
            self._stop_runner()
        subprocess.Popen(["/usr/bin/open", "-a", "Terminal", str(SETUP_COMMAND)])

    def quit_app(self, _):
        if self.runner:
            self.runner.stop()
        rumps.quit_application()


if __name__ == "__main__":
    from AppKit import NSApplication
    # só barra de menus: sem ícone do Python no Dock (1 = NSApplicationActivationPolicyAccessory)
    NSApplication.sharedApplication().setActivationPolicy_(1)
    AmbiLuzApp().run()
