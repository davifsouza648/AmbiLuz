"""Teste do Spotify no Linux, sem mexer nas lâmpadas: python -m ambiluz.platform.linux.check_music [segundos]

Mostra a música, as cores da capa, de onde vem o som e a força do grave."""
from __future__ import annotations

import sys
import time

from ...audio import AudioError
from ...labels import colour_name
from ...music import HZ, WINDOW, BassMeter
from ...spotify import cover_palette
from . import audio, spotify


def main(seconds=20.0) -> int:
    state, track = spotify.now_playing()
    print(f"Spotify: {state}" + (f" · {track.name} — {track.artist}" if track else ""))
    if track and track.artwork.startswith("https://"):
        colours = cover_palette(spotify.download(track.artwork))
        print("Cores da capa: " + (", ".join(colour_name(h, s) for h, s in colours) or "nenhuma (capa cinza)"))
    a = audio.AppAudio(spotify.APP)
    try:
        a.start()
    except AudioError as e:
        print(f"Sem som do Spotify neste computador ({type(e).__name__}: {e}). Dê play e tente de novo.")
        return 1
    objects = audio.dump()
    names = {o["id"]: (o.get("info") or {}).get("props", {}).get("node.name") for o in objects}
    print("Som vindo de: " + ", ".join(str(names.get(i)) for i in audio.sources(objects, a.name)))
    meter, beats, shown, last, end = BassMeter(), 0, 0.0, time.monotonic(), time.monotonic() + seconds
    while (t0 := time.monotonic()) < end:
        x, got = a.latest(WINDOW)
        level, silent, beat = meter.update(x, t0 - last)
        last, beats = t0, beats + beat
        if beat or t0 - shown > 0.5:
            shown = t0
            late = "sem som chegando" if t0 - got > 1 else "silêncio" if silent else ""
            print(f"grave {'█' * int(level * 30):30} {'BATIDA' if beat else late}", flush=True)
        time.sleep(max(0.0, 1 / HZ - (time.monotonic() - t0)))
    a.stop()
    print(f"{beats} batidas em {seconds:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(*(float(v) for v in sys.argv[1:2])))
