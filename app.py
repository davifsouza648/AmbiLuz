"""AmbiLuz — ícone na barra de menus que deixa a lâmpada da cor do vídeo na tela."""
import threading

import rumps

from ambiluz import config
from ambiluz.runner import AmbiRunner

IDLE = "💡"
WAITING = "💤"  # ligado, esperando Stremio ou YouTube em tela cheia
# nome no menu -> (perfil de cor, quadros/s analisados, comandos/s para a lâmpada)
SPEEDS = {"Rápida (pisca em cenas de ação)": ("rapida", 15, 15),
          "Suave (transições lentas)": ("cinema", 10, 8)}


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
        self.cfg = config.load()
        self.cfg.update(monitor=1, restore_on_stop=True, max_brightness=1.0)  # brilho vem da cena
        if self.cfg.get("profile") not in ("rapida", "cinema"):
            self.cfg["profile"] = "rapida"
        self._apply_speed_cfg(next(n for n, v in SPEEDS.items() if v[0] == self.cfg["profile"]))
        self.runner = None
        self.failed = None

        self.toggle_item = rumps.MenuItem("Ligar", callback=self.toggle)

        self.speed_menu = rumps.MenuItem("Reação")
        for name in SPEEDS:
            it = rumps.MenuItem(name, callback=self.pick_speed)
            it.state = SPEEDS[name][0] == self.cfg["profile"]
            self.speed_menu.add(it)

        self.dark_item = rumps.MenuItem("Apagar em cenas escuras", callback=self.toggle_dark)
        self.dark_item.state = self.cfg.get("dark_off", True)

        self.menu = [self.toggle_item, self.speed_menu, self.dark_item, None,
                     rumps.MenuItem("Sair", callback=self.quit_app)]
        rumps.Timer(self.refresh, 0.4).start()

    # ---------- ligar / desligar ----------
    def toggle(self, _):
        if self.runner:
            r, self.runner = self.runner, None
            threading.Thread(target=r.stop, daemon=True).start()
            self.toggle_item.title = "Ligar"
            self.title = IDLE
            return
        if not config.is_configured(self.cfg):
            rumps.alert("AmbiLuz", "A lâmpada ainda não foi configurada.")
            return
        self.toggle_item.title = "Desligar"
        self.title = "⏳"
        self.runner = AmbiRunner(self.cfg)
        threading.Thread(target=self._start, args=(self.runner,), daemon=True).start()

    def _start(self, runner):
        try:
            runner.start()
            if runner is not self.runner:  # desligaram enquanto conectava
                runner.stop()
                return
            config.save(self.cfg)  # guarda IP/protocolo que funcionaram
        except Exception as e:
            if runner is self.runner:
                self.failed = str(e)

    def refresh(self, _):
        if self.failed:
            self.failed = None
            self.runner = None
            self.toggle_item.title = "Ligar"
            self.title = IDLE
            rumps.alert("AmbiLuz", "Não consegui falar com a lâmpada.\n\n"
                        "Ela está ligada no interruptor e no mesmo Wi-Fi do Mac? Tente de novo.")
            return
        r = self.runner
        if r and r.running:
            if not r.watching:
                self.title = WAITING
            elif r.dark:
                self.title = "🌑"
            else:
                self.title = "⚠️" if r.drm_warning else hue_emoji(*r.current)

    # ---------- reação ----------
    def _apply_speed_cfg(self, name):
        profile, fps, send_hz = SPEEDS[name]
        self.cfg.update(profile=profile, fps=fps, send_hz=send_hz)

    def pick_speed(self, item):
        for it in self.speed_menu.values():
            it.state = it is item
        self._apply_speed_cfg(item.title)
        config.save(self.cfg)
        if self.runner:
            self.runner.set_speed(self.cfg["profile"], self.cfg["fps"], self.cfg["send_hz"])

    def toggle_dark(self, item):
        item.state = not item.state
        self.cfg["dark_off"] = bool(item.state)
        config.save(self.cfg)

    def quit_app(self, _):
        if self.runner:
            self.runner.stop()
        rumps.quit_application()


if __name__ == "__main__":
    from AppKit import NSApplication
    # só barra de menus: sem ícone do Python no Dock (1 = NSApplicationActivationPolicyAccessory)
    NSApplication.sharedApplication().setActivationPolicy_(1)
    AmbiLuzApp().run()
