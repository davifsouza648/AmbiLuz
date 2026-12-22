"""Janelas do macOS (Quartz): lista e captura de uma só, mesmo com outras por cima."""
from __future__ import annotations

import numpy as np
import Quartz as Q

from ..common import Window

# apps de vídeo: qualquer janela visível conta
PLAYERS = {"VLC", "IINA", "QuickTime Player", "Infuse", "Infuse 7", "Infuse 8", "Plex", "Plex HTPC",
           "Kodi", "mpv", "Movist", "Movist Pro", "Elmedia Player", "TV", "Jellyfin Media Player"}
BROWSERS = {"Firefox", "Google Chrome", "Safari", "Arc", "Brave Browser", "Microsoft Edge", "Opera",
            "Vivaldi", "Chromium", "Orion", "Zen", "Zen Browser", "Firefox Developer Edition"}
STREMIO = {"Stremio"}
SPOTIFY = {"Spotify"}
# nunca são "vídeo em tela cheia"
IGNORE = {"Finder", "Dock", "Window Server", "loginwindow", "Control Center", "Notification Center",
          "Spotlight", "screencaptureui", "AmbiLuz", "Python", "Terminal", "iTerm2", "Code"}
PLAYERS_HINT = "VLC, IINA, QuickTime…"


def app_label(app: str) -> str:
    return app


def _displays():
    err, ids, n = Q.CGGetActiveDisplayList(16, None, None)
    return [Q.CGDisplayBounds(i) for i in ids[:n]] if err == 0 else [Q.CGDisplayBounds(Q.CGMainDisplayID())]


def _is_fullscreen(b, displays) -> bool:
    return any(abs(b["X"] - d.origin.x) < 2 and abs(b["Y"] - d.origin.y) < 2
               and b["Width"] >= d.size.width - 2 and b["Height"] >= d.size.height - 2 for d in displays)


def list_windows() -> list[Window]:
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    out, displays = [], None
    for w in Q.CGWindowListCopyWindowInfo(opts, Q.kCGNullWindowID) or []:  # já vem da frente para trás
        if w.get("kCGWindowLayer", 0) != 0:
            continue
        b = w.get("kCGWindowBounds")
        if not b:
            continue
        displays = displays or _displays()
        out.append(Window(w["kCGWindowNumber"], w.get("kCGWindowOwnerName") or "", w.get("kCGWindowName") or "",
                          b["X"], b["Y"], b["Width"], b["Height"], _is_fullscreen(b, displays)))
    return out


def covered(window_id: int, box=(0.0, 0.0, 1.0, 1.0)) -> float:
    return 0.0   # a captura é só da janela: o que está por cima não aparece


def capture_state() -> str:
    return "ok"


def can_grab() -> bool:
    return True


def prepare_capture(retry=False):
    pass         # o macOS pergunta sozinho na primeira captura


def grab_window(window_id: int, target_w: int = 160) -> np.ndarray | None:
    """Captura a janela -> RGB float (h,w,3) pequeno."""
    img = Q.CGWindowListCreateImage(Q.CGRectNull, Q.kCGWindowListOptionIncludingWindow, window_id,
                                    Q.kCGWindowImageBoundsIgnoreFraming | Q.kCGWindowImageNominalResolution)
    if img is None:
        return None
    w, h, bpr = Q.CGImageGetWidth(img), Q.CGImageGetHeight(img), Q.CGImageGetBytesPerRow(img)
    if w == 0 or h == 0:
        return None
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(img))
    frame = np.frombuffer(data, np.uint8).reshape(h, bpr // 4, 4)[:, :w]
    step = max(1, w // target_w)
    return frame[::step, ::step, 2::-1].astype(np.float32) / 255.0  # BGRA -> RGB
