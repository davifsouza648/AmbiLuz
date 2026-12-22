"""O app do Spotify no Mac, por AppleScript, sem conta de desenvolvedor nem login.

Na primeira vez o macOS pergunta se o AmbiLuz pode controlar o Spotify (Automação).
Nunca abre o Spotify: só pergunta quando ele já está aberto."""
from __future__ import annotations

import subprocess
import time

import numpy as np

from ..common import Track

APP = "com.spotify.client"   # bundle id

SCRIPT = f'''if application id "{APP}" is running then
    tell application id "{APP}"
        with timeout of 3 seconds
            set s to player state as text
            if s is "stopped" then return s
            set t to current track
            return s & tab & (id of t) & tab & (name of t) & tab & (artist of t) & tab & (artwork url of t)
        end timeout
    end tell
end if
return "closed"'''


def now_playing():
    r = subprocess.run(["/usr/bin/osascript", "-e", SCRIPT], capture_output=True, text=True, timeout=8)
    if r.returncode != 0:
        if "-1743" in r.stderr:  # o usuário não deixou controlar o Spotify
            return "denied", None
        if "-1712" not in r.stderr:  # -1712: Spotify ocupado, tenta no próximo
            print(f"[AmbiLuz] Spotify: {r.stderr.strip()}", flush=True)
        return None, None
    parts = r.stdout.rstrip("\n").split("\t")
    if len(parts) < 5:
        return (parts[0] if parts[0] in ("stopped", "closed") else "stopped"), None
    state, tid, name, artist, art = parts[:5]
    return (state if state in ("playing", "paused") else "stopped"), Track(tid, name, artist, art)


def wait_change(timeout: float):
    time.sleep(timeout)   # o AppleScript não avisa quando a música muda


def download(url):
    """Baixa pelo macOS (certificados do sistema; o Python do app não traz os dele)."""
    from Foundation import NSURL, NSData
    data, err = NSData.dataWithContentsOfURL_options_error_(NSURL.URLWithString_(url), 0, None)
    if data is None:
        raise ConnectionError(str(err.localizedDescription()) if err else "falha no download")
    return data


def decode_image(data, size=48) -> np.ndarray:
    """Imagem (JPEG/PNG, NSData) -> RGB float (size, size, 3)."""
    import Quartz as Q
    from AppKit import NSBitmapImageRep
    rep = NSBitmapImageRep.imageRepWithData_(data)
    if rep is None:
        raise ValueError("imagem inválida")
    ctx = Q.CGBitmapContextCreate(None, size, size, 8, size * 4, Q.CGColorSpaceCreateWithName(Q.kCGColorSpaceSRGB),
                                  Q.kCGImageAlphaPremultipliedLast)
    Q.CGContextDrawImage(ctx, Q.CGRectMake(0, 0, size, size), rep.CGImage())
    img = Q.CGBitmapContextCreateImage(ctx)
    raw = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(img))
    bpr = Q.CGImageGetBytesPerRow(img)
    px = np.frombuffer(raw, np.uint8).reshape(size, bpr // 4, 4)[:, :size, :3]
    return px.astype(np.float32) / 255.0
