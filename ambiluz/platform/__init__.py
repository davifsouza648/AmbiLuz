"""O que depende do sistema: janelas, captura, som e Spotify.

Cada sistema tem os mesmos módulos, com as mesmas funções:

windows  list_windows() -> [Window], da frente para trás
         grab_window(id, target_w=160) -> RGB float32 (h, w, 3) de 0 a 1, ou None
         covered(id, box) -> quanto (0 a 1) daquela parte da janela está tapado por outras
         capture_state() -> ok | denied | stopped | error; can_grab() -> já tem permissão
         prepare_capture(retry=False): pede a permissão, se faltar
         PLAYERS, BROWSERS, STREMIO, SPOTIFY, IGNORE: nomes de apps, como em Window.app
         app_label(app) -> nome para mostrar; PLAYERS_HINT: exemplos de players
audio    AppAudio(app), uma ambiluz.audio.AudioBuffer com start() e stop()
spotify  APP: o app para AppAudio
         now_playing() -> (state, Track ou None); state None = sem resposta, vale o anterior
         wait_change(timeout): espera uma mudança, se o sistema avisar; senão, só o tempo
         download(url) -> bytes; decode_image(data, size) -> RGB float32 (size, size, 3)
"""
import importlib
import sys

NAME = "macos" if sys.platform == "darwin" else "linux"


def backend(module: str):
    return importlib.import_module(f".{NAME}.{module}", __name__)
