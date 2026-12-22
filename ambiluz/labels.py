"""Nomes e textos que aparecem na interface: cores, brancos, ajustes e estados."""
from __future__ import annotations

SPEEDS = {"rapida": "Rápida (pisca junto com explosões)", "cinema": "Suave (transições lentas)"}
BRIGHTNESS = {"adaptive": "Imersivo (se adapta como o olho)",
              "screen": "Segue o brilho da tela",
              "fixed": "Fixo (só a cor muda)"}

# nomes das cores no cartão: (nome, matiz na tela, saturação)
COLOURS = [("Vermelho", 0, 1.0), ("Laranja", 22, 1.0), ("Âmbar", 38, 1.0), ("Amarelo", 54, 1.0),
           ("Lima", 85, 1.0), ("Verde", 125, 1.0), ("Menta", 155, 0.8), ("Ciano", 185, 1.0),
           ("Azul-céu", 205, 0.85), ("Azul", 228, 1.0), ("Índigo", 250, 1.0), ("Roxo", 272, 1.0),
           ("Violeta", 290, 0.85), ("Magenta", 310, 1.0), ("Rosa", 332, 0.8), ("Rosa-claro", 345, 0.45)]
# (nome, kelvin, cor da bolinha)
WHITES = [("Branco quente", 2700, (1.0, 0.78, 0.54)), ("Branco suave", 3300, (1.0, 0.85, 0.68)),
          ("Branco neutro", 4000, (1.0, 0.92, 0.82)), ("Luz do dia", 5000, (1.0, 0.97, 0.94)),
          ("Branco frio", 6500, (0.88, 0.93, 1.0))]

# o que o Spotify está fazendo, para o cartão e para a primeira linha do menu
SPOTIFY_CARD = {"paused": "♪ Spotify pausado", "stopped": "♪ Spotify parado", "closed": "♪ Spotify fechado",
                "denied": "♪ Sem permissão no Spotify"}
SPOTIFY_STATUS = {"paused": "Spotify pausado", "stopped": "Spotify parado",
                  "closed": "Abra o Spotify e dê play",
                  "denied": "Libere o AmbiLuz em Ajustes do Sistema → Privacidade → Automação → Spotify"}


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def short(text, n=28):
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def kelvin_rgb(k):
    pts = [(kk, rgb) for _, kk, rgb in WHITES]
    if k <= pts[0][0]:
        return pts[0][1]
    for (k0, c0), (k1, c1) in zip(pts, pts[1:]):
        if k <= k1:
            t = (k - k0) / (k1 - k0)
            return tuple(a + (b - a) * t for a, b in zip(c0, c1))
    return pts[-1][1]


def white_name(k):
    return min(WHITES, key=lambda w: abs(w[1] - k))[0]


def colour_name(h, s):
    """Nome da cor da paleta mais parecida, ou "Cor personalizada"."""
    if s < 0.15:
        return "Branco (cor)"
    best = min(COLOURS, key=lambda c: abs((c[1] - h + 180) % 360 - 180) + 60 * abs(c[2] - s))
    close = abs((best[1] - h + 180) % 360 - 180) < 10 and abs(best[2] - s) < 0.2
    return best[0] if close else "Cor personalizada"
