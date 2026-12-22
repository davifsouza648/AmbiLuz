"""O código comum importa em qualquer sistema sem módulo falso, e os dois lados têm as mesmas funções."""
import ast
import subprocess
import sys
from pathlib import Path

import pytest

from ambiluz import platform

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "ambiluz"
CONTRACT = {"windows": {"list_windows", "grab_window", "covered", "capture_state", "can_grab", "prepare_capture", "app_label", "PLAYERS", "BROWSERS", "STREMIO", "SPOTIFY",
                        "IGNORE", "PLAYERS_HINT"},
            "audio": {"AppAudio"},
            "spotify": {"APP", "now_playing", "wait_change", "download", "decode_image"}}


def names(path):
    out = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Assign):
            out |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return out


@pytest.mark.parametrize("system", ["macos", "linux"])
@pytest.mark.parametrize("module", CONTRACT)
def test_mesmo_contrato(system, module):
    assert CONTRACT[module] <= names(PKG / "platform" / system / f"{module}.py")


def modules():
    other = "macos" if platform.NAME == "linux" else "linux"
    for p in sorted(PKG.rglob("*.py")):
        rel = p.relative_to(ROOT).with_suffix("")
        if other in rel.parts or "ui_qt" in rel.parts and platform.NAME != "linux":
            continue
        if p.stem == "menuviews" and platform.NAME != "macos":
            continue
        yield ".".join(rel.parts).removesuffix(".__init__")


@pytest.mark.parametrize("module", list(modules()))
def test_importa_sozinho(module):
    """Num processo limpo, para pegar também importação circular."""
    r = subprocess.run([sys.executable, "-c", f"import {module}"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
