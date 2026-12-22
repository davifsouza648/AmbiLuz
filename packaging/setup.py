"""Empacota o AmbiLuz como um .app autônomo (py2app). Use o install.sh, que chama este arquivo."""
import os
import sys

from setuptools import setup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
VERSION = "2.4"

setup(
    name="AmbiLuz",
    app=[os.path.join(ROOT, "app.py")],
    options={"py2app": {
        "iconfile": os.environ.get("AMBILUZ_ICON", os.path.join(ROOT, ".build", "AmbiLuz.icns")),
        "packages": ["ambiluz", "tinytuya", "numpy", "rumps", "cryptography",
                     "tuya_sharing", "segno", "paho"],
        "includes": ["Quartz", "AppKit", "Foundation", "objc", "ScreenCaptureKit", "CoreMedia"],
        "excludes": ["tkinter", "PIL", "setuptools", "pip", "wheel", "py2app"],
        "plist": {
            "CFBundleName": "AmbiLuz",
            "CFBundleDisplayName": "AmbiLuz",
            "CFBundleIdentifier": "local.ambiluz.app",
            "CFBundleVersion": VERSION,
            "CFBundleShortVersionString": VERSION,
            "LSUIElement": True,  # só barra de menus, sem ícone no Dock
            "LSMinimumSystemVersion": "12.0",
            "NSScreenCaptureUsageDescription": "O AmbiLuz lê as cores do vídeo e o som do Spotify para sincronizar as lâmpadas.",
            "NSAppleEventsUsageDescription": "O AmbiLuz vê qual música está tocando no Spotify para as lâmpadas ficarem nas cores da capa do álbum.",
            "NSLocalNetworkUsageDescription": "O AmbiLuz procura e controla as lâmpadas pela rede Wi-Fi da casa.",
            "NSHumanReadableCopyright": "AmbiLuz",
        },
    }},
)
