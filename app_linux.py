#!/usr/bin/env python3
"""AmbiLuz no Linux (KDE Plasma, Wayland): python app_linux.py [--segundo-plano | --sair]"""
import sys

from ambiluz.ui_qt.app import main

if __name__ == "__main__":
    sys.exit(main())
