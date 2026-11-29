"""Encontra a janela do vídeo (Stremio ou YouTube em tela cheia no Firefox) e captura só ela."""
from __future__ import annotations

import numpy as np
import Quartz as Q

MIN_W, MIN_H = 400, 300


def _displays():
    err, ids, n = Q.CGGetActiveDisplayList(16, None, None)
    return [Q.CGDisplayBounds(i) for i in ids[:n]] if err == 0 else [Q.CGDisplayBounds(Q.CGMainDisplayID())]


def _is_fullscreen(b, displays) -> bool:
    return any(abs(b["X"] - d.origin.x) < 2 and abs(b["Y"] - d.origin.y) < 2
               and b["Width"] >= d.size.width - 2 and b["Height"] >= d.size.height - 2 for d in displays)


def find_target():
    """Retorna (window_id, rótulo) da janela de vídeo mais à frente, ou None."""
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
        if owner == "Stremio":
            return w["kCGWindowNumber"], "Stremio"
        if owner == "Firefox" and "YouTube" in title:
            displays = displays or _displays()
            if _is_fullscreen(b, displays):
                return w["kCGWindowNumber"], "YouTube"
    return None


def grab_window(window_id: int, target_w: int = 160) -> np.ndarray | None:
    """Captura a janela (mesmo coberta por outras) -> RGB float (h,w,3) pequeno."""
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
