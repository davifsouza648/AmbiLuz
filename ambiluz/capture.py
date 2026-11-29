"""Encontra a janela do vídeo e captura só ela (mesmo com outras janelas por cima)."""
from __future__ import annotations

import numpy as np
import Quartz as Q

MIN_W, MIN_H = 400, 300

# apps de vídeo: qualquer janela visível conta
PLAYERS = {"VLC", "IINA", "QuickTime Player", "Infuse", "Infuse 7", "Infuse 8", "Plex", "Plex HTPC",
           "Kodi", "mpv", "Movist", "Movist Pro", "Elmedia Player", "TV", "Jellyfin Media Player"}
BROWSERS = {"Firefox", "Google Chrome", "Safari", "Arc", "Brave Browser", "Microsoft Edge", "Opera",
            "Vivaldi", "Chromium", "Orion", "Zen", "Zen Browser", "Firefox Developer Edition"}
# sites de vídeo: só em tela cheia, para não pegar o navegador numa página qualquer
VIDEO_SITES = ("YouTube", "Netflix", "Prime Video", "Disney+", "Max", "HBO", "Globoplay", "Twitch",
               "Crunchyroll", "Apple TV", "Paramount+", "Star+", "Pluto TV", "Vimeo", "Kick", "Mubi")
# nunca são "vídeo em tela cheia"
IGNORE = {"Finder", "Dock", "Window Server", "loginwindow", "Control Center", "Notification Center",
          "Spotlight", "screencaptureui", "AmbiLuz", "Python", "Terminal", "iTerm2", "Code"}

SOURCE_NAMES = {
    "stremio": "Stremio",
    "players": "Players de vídeo (VLC, IINA, QuickTime…)",
    "browsers": "Sites de vídeo em tela cheia (YouTube, Netflix…)",
    "fullscreen": "Qualquer app em tela cheia (jogos…)",
}
# conteúdo com DRM sai preto na captura
DRM_SITES = ("Netflix", "Prime Video", "Disney+", "Max", "HBO", "Apple TV", "Paramount+", "Star+", "Globoplay")


def _displays():
    err, ids, n = Q.CGGetActiveDisplayList(16, None, None)
    return [Q.CGDisplayBounds(i) for i in ids[:n]] if err == 0 else [Q.CGDisplayBounds(Q.CGMainDisplayID())]


def _is_fullscreen(b, displays) -> bool:
    return any(abs(b["X"] - d.origin.x) < 2 and abs(b["Y"] - d.origin.y) < 2
               and b["Width"] >= d.size.width - 2 and b["Height"] >= d.size.height - 2 for d in displays)


def _site(title: str):
    return next((s for s in VIDEO_SITES if s in title), None)


def find_target(sources: dict | None = None):
    """Retorna (window_id, rótulo) da janela de vídeo mais à frente, ou None."""
    sources = sources or {"stremio": True, "browsers": True}
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    windows = Q.CGWindowListCopyWindowInfo(opts, Q.kCGNullWindowID) or []
    displays = None
    for w in windows:  # já vem da frente para trás
        if w.get("kCGWindowLayer", 0) != 0:
            continue
        b = w.get("kCGWindowBounds", {})
        if b.get("Width", 0) < MIN_W or b.get("Height", 0) < MIN_H:
            continue
        owner = w.get("kCGWindowOwnerName") or ""
        title = w.get("kCGWindowName") or ""
        wid = w["kCGWindowNumber"]
        if owner == "Stremio":
            if sources.get("stremio"):
                return wid, "Stremio"
            continue
        if owner in PLAYERS:
            if sources.get("players"):
                return wid, owner
            continue
        if owner in IGNORE:
            continue
        want_browser = owner in BROWSERS and sources.get("browsers")
        if not (want_browser or sources.get("fullscreen")):
            continue
        displays = displays or _displays()
        if not _is_fullscreen(b, displays):
            continue
        site = _site(title) if owner in BROWSERS else None
        if want_browser and site:
            return wid, site
        if sources.get("fullscreen"):
            return wid, site or owner
    return None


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
