"""Teste do vídeo no Linux, sem mexer nas lâmpadas: python -m ambiluz.platform.linux.check [segundos]

Mostra a janela escolhida, a cor calculada, os quadros por segundo e o uso de CPU."""
from __future__ import annotations

import resource
import sys
import time

from ...capture import VideoRegion, covered, find_target, grab_window
from ...engine import PROFILES, LightChannel, SceneAnalyzer
from ...labels import colour_name
from . import capture

SOURCES = {"stremio": True, "players": True, "browsers": True, "fullscreen": False}


def cpu() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def main(seconds=60.0) -> int:
    print("Pedindo para ver a tela. Se o Plasma perguntar, escolha o monitor e deixe marcado\n"
          "\"Permitir restaurar em sessões futuras\".", flush=True)
    capture.screen.request()
    while capture.screen.state == "starting":
        time.sleep(0.1)
    if capture.screen.state != "on":
        print(f"A captura não ligou: {capture.screen.message}")
        return 1
    for s in capture.screen.streams:
        print(f"Monitor em {s.position}, tamanho {s.size}")
    profile, scene, channel, region = PROFILES["rapida"], SceneAnalyzer(), LightChannel("full"), VideoRegion()
    end, last, shown = time.monotonic() + seconds, time.monotonic(), 0.0
    frames, cpu0, wall0, wid = 0, cpu(), time.monotonic(), None
    while (t0 := time.monotonic()) < end:
        target = find_target(SOURCES)
        rgb = grab_window(target[0]) if target else None
        if rgb is not None and target[2]:
            if target[0] != wid:
                region.reset()
                wid = target[0]
            rgb = region.crop(rgb, t0)
            if rgb is not None and covered(target[0], region.relative_box()) > 0.5:
                rgb = None
        text = "nenhum vídeo na tela"
        if rgb is not None:
            frames += 1
            h, s, v = channel.update(scene.frame(rgb, min(0.5, t0 - last), {"full"}), profile, "adaptive")
            text = f"{target[1]} {rgb.shape[1]}x{rgb.shape[0]}: {colour_name(h, s)}, brilho {v:.0%}"
            if rgb.max() <= 1 / 255:
                text += "  (tela preta: vídeo protegido?)"
        elif target:
            text = f"{target[1]}: procurando o player, ou ele está parado ou tapado"
        last = t0
        capture.screen.last_use = t0   # aqui a captura fica ligada mesmo sem vídeo
        if t0 - shown > 1:
            wall = t0 - wall0
            print(f"{text}  | CPU {100 * (cpu() - cpu0) / max(wall, 0.01):.0f}%, {frames / max(wall, 0.01):.0f} análises/s",
                  flush=True)
            shown, frames, cpu0, wall0 = t0, 0, cpu(), t0
        time.sleep(max(0.0, 1 / profile.fps - (time.monotonic() - t0)))
    capture.screen.stop()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(*(float(a) for a in sys.argv[1:2])))
    except KeyboardInterrupt:
        capture.screen.stop()
