"""AmbiLuz — ícone na barra de menus que deixa as lâmpadas da cor do vídeo na tela."""
import plistlib
import queue
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path

import rumps

from ambiluz import cloud_key, config, discovery
from ambiluz.capture import SOURCE_NAMES
from ambiluz.runner import AmbiRunner, identify_offline

IDLE = "💡"
WAITING = "💤"  # ligado, esperando um vídeo

SPEEDS = {"rapida": "Rápida (pisca junto com explosões)", "cinema": "Suave (transições lentas)"}
BRIGHTNESS = {"adaptive": "Imersivo (se adapta como o olho)",
              "screen": "Segue o brilho da tela",
              "fixed": "Fixo (só a cor muda)"}
CAPS = [1.0, 0.8, 0.6, 0.4, 0.25]

TUYA_SITE = "https://platform.tuya.com"
TUYA_HELP = ("Lâmpadas Tuya (Elgin Smart, Smart Life…) só aceitam comandos com uma chave que fica "
             "na nuvem da Tuya. Para o AmbiLuz buscar as chaves:\n\n"
             "1. Coloque as lâmpadas no app Smart Life.\n"
             "2. No site da Tuya: Cloud → Development → Create Cloud Project "
             "(Smart Home, data center Western America).\n"
             "3. No projeto: Devices → Link App Account, e escaneie o QR code pelo Smart Life.\n"
             "4. Copie o Access ID da aba Overview e cole abaixo.")


def _bundle():
    if not getattr(sys, "frozen", False):
        return None
    from Foundation import NSBundle
    p = Path(NSBundle.mainBundle().bundlePath())
    return p if p.suffix == ".app" else None


BUNDLE = _bundle()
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


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


class AmbiLuzApp(rumps.App):
    def __init__(self):
        super().__init__("AmbiLuz", title=IDLE, quit_button=None)
        self.cfg = config.load()
        self.runner = None
        self.failed = None
        self.ui = queue.Queue()      # trabalho de threads que precisa rodar na thread do menu
        self.online = None           # ids que responderam na última busca (None = ainda não buscou)
        self.searching = False

        self.status_item = rumps.MenuItem("Desligado")
        self.toggle_item = rumps.MenuItem("Ligar", callback=self.toggle)

        self.speed_menu = rumps.MenuItem("Reação")
        for key, label in SPEEDS.items():
            self.speed_menu.add(rumps.MenuItem(label, callback=partial(self.pick_speed, key)))

        self.bright_menu = rumps.MenuItem("Brilho")
        for key, label in BRIGHTNESS.items():
            self.bright_menu.add(rumps.MenuItem(label, callback=partial(self.pick_brightness, key)))
        self.bright_menu.add(rumps.separator)
        self.bright_menu.add(rumps.MenuItem("Intensidade máxima"))
        for cap in CAPS:
            self.bright_menu.add(rumps.MenuItem(f"    {int(cap * 100)}%", callback=partial(self.pick_cap, cap)))

        self.sources_menu = rumps.MenuItem("Fontes de vídeo")
        for key, label in SOURCE_NAMES.items():
            self.sources_menu.add(rumps.MenuItem(label, callback=partial(self.toggle_source, key)))

        self.dark_item = rumps.MenuItem("Apagar em cenas escuras", callback=self.toggle_dark)
        self.lights_menu = rumps.MenuItem("Lâmpadas")
        self.login_item = rumps.MenuItem("Abrir e ligar ao iniciar o Mac",
                                         callback=self.toggle_login if BUNDLE else None)

        self.menu = [self.status_item, None, self.toggle_item, None,
                     self.lights_menu, self.speed_menu, self.bright_menu, self.sources_menu, self.dark_item, None,
                     self.login_item, rumps.MenuItem("Sair", callback=self.quit_app)]
        self._sync_checks()
        self._build_lights_menu()
        rumps.Timer(self.refresh, 0.4).start()

        # atualiza IPs e quem está ligado; na primeira vez, oferece configurar
        self._search(silent=True, use_cloud=not config.load_cloud_devices())
        if self.cfg.get("autostart") and config.is_configured(self.cfg):
            self._once(1, lambda: self.runner or self.toggle(None))

    # ---------- utilidades ----------
    def _once(self, delay, fn):
        def run(timer):
            timer.stop()
            fn()
        rumps.Timer(run, delay).start()

    def _later(self, fn):
        """Agenda fn na thread do menu (chamado de outras threads)."""
        self.ui.put(fn)

    def _set(self, key, value):
        self.cfg[key] = value
        config.update(**{key: value})
        if self.runner:
            self.runner.cfg[key] = value

    def _sync_checks(self):
        for key, label in SPEEDS.items():
            self.speed_menu[label].state = self.cfg["profile"] == key
        for key, label in BRIGHTNESS.items():
            self.bright_menu[label].state = self.cfg["brightness_mode"] == key
        for cap in CAPS:
            self.bright_menu[f"    {int(cap * 100)}%"].state = abs(self.cfg["max_brightness"] - cap) < 0.01
        for key, label in SOURCE_NAMES.items():
            self.sources_menu[label].state = bool(self.cfg["sources"].get(key))
        self.dark_item.state = bool(self.cfg.get("dark_off"))
        self.login_item.state = LOGIN_AGENT.exists()

    # ---------- menu de lâmpadas ----------
    def _build_lights_menu(self):
        m = self.lights_menu
        if len(m):
            m.clear()
        lights = self.cfg["lights"]
        seen = set()
        for lid, l in lights.items():
            title = l.get("name") or lid
            if self.online is not None and lid not in self.online:
                title += "  (não respondeu)"
            while title in seen:
                title += " "
            seen.add(title)
            item = rumps.MenuItem(title)
            item.state = bool(l.get("enabled"))
            use = rumps.MenuItem("Usar esta lâmpada", callback=partial(self.toggle_light, lid))
            use.state = item.state
            item.add(use)
            item.add(rumps.separator)
            item.add(rumps.MenuItem("Posição:"))
            for pos, label in config.POSITIONS.items():
                it = rumps.MenuItem(f"    {label}", callback=partial(self.pick_position, lid, pos))
                it.state = l.get("position", "full") == pos
                item.add(it)
            item.add(rumps.separator)
            item.add(rumps.MenuItem("Piscar para identificar", callback=partial(self.identify, lid)))
            m.add(item)
        if not lights:
            m.add(rumps.MenuItem("Nenhuma lâmpada ainda"))
        m.add(rumps.separator)
        m.add(rumps.MenuItem("Procurando na rede…" if self.searching else "Procurar lâmpadas na rede",
                             callback=None if self.searching else (lambda _: self._search(silent=False))))
        m.add(rumps.MenuItem("Conta Tuya (chaves das lâmpadas)…", callback=self.tuya_account))

    def _search(self, silent, use_cloud=True):
        if self.searching:
            return
        self.searching = True
        self._build_lights_menu()

        def work():
            try:
                report = discovery.discover(use_cloud=use_cloud)
            except Exception as e:
                report = {"error": str(e)}
            self._later(lambda: self._search_done(report, silent))
        threading.Thread(target=work, daemon=True).start()

    def _search_done(self, report, silent):
        self.searching = False
        self.cfg = config.load()
        if "error" not in report:
            self.online = report["online"]
        self._build_lights_menu()
        if silent:
            if not self.cfg["lights"] and not config.load_cloud():
                if rumps.alert("Bem-vindo ao AmbiLuz",
                               "Não achei nenhuma lâmpada que eu já saiba controlar.\n\n"
                               "Lâmpadas Tuya (Elgin Smart, Smart Life…) precisam de uma conta Tuya "
                               "para o AmbiLuz conseguir as chaves. Configurar agora?",
                               ok="Configurar", cancel="Depois"):
                    self.tuya_account(None)
            return
        if "error" in report:
            rumps.alert("AmbiLuz", f"A busca falhou: {report['error']}")
            return
        on = [l["name"] for k, l in self.cfg["lights"].items() if k in report["online"]]
        off = [l["name"] for k, l in self.cfg["lights"].items() if k not in report["online"]]
        msg = []
        if on:
            msg.append("Na rede: " + ", ".join(on))
        if off:
            msg.append("Não responderam (desligadas no interruptor?): " + ", ".join(off))
        if report.get("new"):
            msg.append("Novas: " + ", ".join(report["new"]))
        if report.get("no_key"):
            msg.append(f"{plural(len(report['no_key']), 'aparelho Tuya', 'aparelhos Tuya')} sem chave. "
                       "Se for lâmpada, adicione no Smart Life vinculado à sua conta Tuya.")
        if report.get("cloud_error"):
            msg.append("Não consegui falar com a nuvem Tuya (usei as chaves já salvas). "
                       "Se você trocou o Access Secret, use Conta Tuya…")
        rumps.alert("Lâmpadas", "\n\n".join(msg) or "Nenhuma lâmpada encontrada.")
        if self.runner:
            self._restart()

    def toggle_light(self, lid, _):
        enabled = not self.cfg["lights"][lid].get("enabled")
        self.cfg = config.update_light(lid, enabled=enabled)
        self._build_lights_menu()
        if self.runner:
            self._restart()

    def pick_position(self, lid, pos, _):
        self.cfg = config.update_light(lid, position=pos)
        self._build_lights_menu()
        if self.runner:
            self.runner.set_position(lid, pos)

    def identify(self, lid, _):
        if self.runner and self.runner.identify(lid):
            return
        info = self.cfg["lights"][lid]

        def work():
            try:
                identify_offline(lid, info)
            except Exception as e:
                msg = str(e)
                self._later(lambda: rumps.alert("AmbiLuz", f"Não consegui piscar {info.get('name')}.\n\n{msg}"))
        threading.Thread(target=work, daemon=True).start()

    def tuya_account(self, _):
        creds = config.load_cloud() or {}
        while True:
            w = rumps.Window(message=TUYA_HELP, title="Conta Tuya: Access ID", default_text=creds.get("apiKey", ""),
                             ok="Continuar", cancel="Cancelar", dimensions=(360, 24))
            w.add_button("Abrir site da Tuya")
            r = w.run()
            if r.clicked == 2:
                subprocess.Popen(["/usr/bin/open", TUYA_SITE])
                continue
            break
        access_id = r.text.strip()
        if r.clicked != 1 or not access_id:
            return
        r = rumps.Window(message="Agora cole o Access Secret (Client Secret), da mesma aba Overview.",
                         title="Conta Tuya: Access Secret", ok="Buscar lâmpadas", cancel="Cancelar",
                         dimensions=(360, 24), secure=True).run()
        secret = r.text.strip()
        if r.clicked != 1 or not secret:
            return
        self.searching = True
        self._build_lights_menu()

        def work():
            try:
                report = cloud_key.link_account(access_id, secret)
                self._later(lambda: self._search_done(report, silent=False))
            except Exception as e:
                msg = str(e)

                def fail():
                    self.searching = False
                    self._build_lights_menu()
                    rumps.alert("Conta Tuya", f"{msg}\n\nConfira o data center do projeto, se a conta "
                                "Smart Life foi vinculada e se as lâmpadas aparecem na aba Devices.")
                self._later(fail)
        threading.Thread(target=work, daemon=True).start()

    # ---------- ligar / desligar ----------
    def toggle(self, _):
        if self.runner:
            self._stop_runner()
            return
        self.cfg = config.load()
        if not config.is_configured(self.cfg):
            if rumps.alert("AmbiLuz", "Nenhuma lâmpada ativada ainda.", ok="Procurar lâmpadas", cancel="Depois"):
                if config.load_cloud() or self.cfg["lights"]:
                    self._search(silent=False)
                else:
                    self.tuya_account(None)
            return
        self.toggle_item.title = "Desligar"
        self.title = "⏳"
        self.status_item.title = "Conectando às lâmpadas…"
        self.runner = AmbiRunner(self.cfg)
        threading.Thread(target=self._start, args=(self.runner,), daemon=True).start()

    def _save_learned(self, runner):
        for lid, (ip, ver) in list(runner.learned.items()):
            config.update_light(lid, ip=ip, version=ver)

    def _stop_runner(self):
        r, self.runner = self.runner, None

        def stop():
            r.stop()
            self._save_learned(r)
        threading.Thread(target=stop, daemon=True).start()
        self.toggle_item.title = "Ligar"
        self.title = IDLE
        self.status_item.title = "Desligado"

    def _restart(self):
        self._stop_runner()
        self._once(2.5, lambda: self.runner or self.toggle(None))

    def _start(self, runner):
        try:
            runner.start()
            if runner is not self.runner:  # desligaram enquanto conectava
                runner.stop()
                return
            self._save_learned(runner)
        except Exception as e:
            if runner is self.runner:
                self.failed = str(e)

    def refresh(self, _):
        while not self.ui.empty():
            try:
                self.ui.get_nowait()()
            except Exception as e:
                print(f"[AmbiLuz] erro no menu: {e!r}", flush=True)
        if self.failed:
            err, self.failed = self.failed, None
            self.runner = None
            self.toggle_item.title = "Ligar"
            self.title = IDLE
            self.status_item.title = "Desligado"
            rumps.alert("AmbiLuz", "Não consegui falar com nenhuma lâmpada.\n\n"
                        "Elas estão ligadas no interruptor e no mesmo Wi-Fi do Mac?\n\n"
                        f"Detalhe: {err}")
            return
        r = self.runner
        if not (r and r.running):
            return
        on, off = r.names()
        count = plural(len(on), "lâmpada", "lâmpadas") + (f", {len(off)} sem resposta" if off else "")
        if r.errors:
            self.title, status = "⚠️", "Uma lâmpada não responde, tentando de novo…"
        elif not r.watching:
            self.title, status = WAITING, f"Esperando um vídeo · {count}"
        elif r.drm_warning:
            self.title, status = "⚠️", f"{r.watching}: tela preta (vídeo protegido contra captura)"
        elif r.dark:
            self.title, status = "🌑", f"{r.watching}: cena escura, lâmpadas apagadas"
        else:
            self.title, status = hue_emoji(*r.current), f"Sincronizando com {r.watching} · {count}"
        if self.status_item.title != status:
            self.status_item.title = status

    # ---------- opções ----------
    def pick_speed(self, key, _):
        self._set("profile", key)
        if self.runner:
            self.runner.set_speed(key)
        self._sync_checks()

    def pick_brightness(self, key, _):
        self._set("brightness_mode", key)
        self._sync_checks()

    def pick_cap(self, cap, _):
        self._set("max_brightness", cap)
        self._sync_checks()

    def toggle_source(self, key, _):
        sources = dict(self.cfg["sources"])
        sources[key] = not sources.get(key)
        self._set("sources", sources)
        self._sync_checks()

    def toggle_dark(self, _):
        self._set("dark_off", not self.cfg.get("dark_off"))
        self._sync_checks()

    def toggle_login(self, _):
        if LOGIN_AGENT.exists():
            LOGIN_AGENT.unlink()
        else:
            LOGIN_AGENT.parent.mkdir(parents=True, exist_ok=True)
            with open(LOGIN_AGENT, "wb") as f:
                plistlib.dump({"Label": "local.ambiluz.app",
                               "ProgramArguments": ["/usr/bin/open", "-a", str(BUNDLE)],
                               "RunAtLoad": True}, f)
        self._set("autostart", LOGIN_AGENT.exists())
        self._sync_checks()

    def quit_app(self, _):
        if self.runner:
            self.runner.stop()
            self._save_learned(self.runner)
        rumps.quit_application()


def _setup_log():
    """No app instalado, erros vão para ~/Library/Logs/AmbiLuz.log (até 1 MB, depois roda)."""
    if not BUNDLE:
        return
    log = config.LOG_PATH
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 1_000_000:
            log.replace(log.with_suffix(".log.1"))
        sys.stdout = sys.stderr = open(log, "a", buffering=1, encoding="utf-8")
    except OSError:
        pass


def main():
    _setup_log()
    from AppKit import NSApplication
    # só barra de menus: sem ícone no Dock (1 = NSApplicationActivationPolicyAccessory)
    NSApplication.sharedApplication().setActivationPolicy_(1)
    AmbiLuzApp().run()


if __name__ == "__main__":
    main()
