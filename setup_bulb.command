#!/bin/bash
cd "$(dirname "$0")"
./.venv/bin/python setup_bulb.py
echo; read -n 1 -s -r -p "Pressione qualquer tecla para fechar…"
