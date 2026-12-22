#!/bin/bash
# Instala o AmbiLuz na conta do usuário, no Nobara ou Fedora com KDE Plasma e Wayland.
# Só pede sudo se faltar algum pacote do sistema, e pergunta antes.
# Depois de instalado, a pasta do projeto pode ser apagada. As configurações ficam em
# ~/.config/ambiluz e sobrevivem a reinstalações.
# uso: ./install-linux.sh [--sem-abrir]
set -e
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DIR="$DATA/ambiluz"
BIN="$HOME/.local/bin/ambiluz"
ID=local.ambiluz.app

[ "$(uname)" = Linux ] || { echo "❌ Este instalador é para o Linux. No Mac, use ./install.sh"; exit 1; }
[ "$(id -u)" != 0 ] || { echo "❌ Rode sem sudo: o AmbiLuz fica só na sua conta."; exit 1; }
PYTHON=/usr/bin/python3
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null \
  || { echo "❌ Preciso do Python 3.10 ou mais novo em $PYTHON."; exit 1; }
if [ "$XDG_SESSION_TYPE" != wayland ] || [[ "$XDG_CURRENT_DESKTOP" != *KDE* ]]; then
  echo "⚠️  Esta sessão não é KDE Plasma com Wayland. Seguir o vídeo não vai funcionar nela."
fi

echo "→ Conferindo os pacotes do sistema…"
MISSING=()
"$PYTHON" -c 'import gi' 2>/dev/null || MISSING+=(python3-gobject)
"$PYTHON" -c 'import gi; gi.require_version("GstApp", "1.0")' 2>/dev/null || MISSING+=(gstreamer1-plugins-base)
command -v pw-record >/dev/null && command -v pw-dump >/dev/null || MISSING+=(pipewire-utils)
[ -e /usr/lib64/gstreamer-1.0/libgstpipewire.so ] || [ -e /usr/lib/gstreamer-1.0/libgstpipewire.so ] \
  || MISSING+=(pipewire-gstreamer)
if [ ${#MISSING[@]} -gt 0 ]; then
  echo "   Faltam: ${MISSING[*]}"
  command -v dnf >/dev/null || { echo "❌ Instale os equivalentes na sua distribuição e rode de novo."; exit 1; }
  read -r -p "   Instalar agora com sudo dnf install? [s/N] " OK
  [[ "$OK" =~ ^[sSyY] ]] || { echo "Nada foi instalado."; exit 1; }
  sudo dnf install "${MISSING[@]}"
fi

# Fecha o AmbiLuz aberto e espera ele devolver as lâmpadas à luz normal
if [ -x "$BIN" ]; then
  for _ in 1 2 3 4 5 6 7 8 9 10; do "$BIN" --sair >/dev/null 2>&1 || break; sleep 1; done
fi

mkdir -p "$DIR"
if [ "$SRC" != "$DIR/app" ]; then
  echo "→ Copiando o app para $DIR…"
  rm -rf "$DIR/app.novo"
  mkdir -p "$DIR/app.novo/packaging"
  cp -r "$SRC/ambiluz" "$SRC/app_linux.py" "$SRC/requirements.txt" "$SRC/requirements-linux.txt" \
    "$SRC/install-linux.sh" "$SRC/uninstall-linux.sh" "$DIR/app.novo/"
  cp "$SRC/packaging/ambiluz.sh" "$SRC/packaging/$ID.png" "$DIR/app.novo/packaging/"
  find "$DIR/app.novo" -name __pycache__ -prune -exec rm -rf {} +
  rm -rf "$DIR/app"
  mv "$DIR/app.novo" "$DIR/app"
fi

echo "→ Instalando as bibliotecas (na primeira vez baixa uns 100 MB)…"
VERSION="$("$PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
if [ ! -x "$DIR/venv/bin/python" ] || [ ! -d "$DIR/venv/lib/python$VERSION" ]; then
  "$PYTHON" -m venv --clear --system-site-packages "$DIR/venv"
fi
"$DIR/venv/bin/python" -m pip install -q --disable-pip-version-check --no-warn-conflicts \
  -r "$DIR/app/requirements-linux.txt"
( cd "$DIR/app" && QT_QPA_PLATFORM=offscreen "$DIR/venv/bin/python" -c 'import ambiluz.ui_qt.app' ) \
  || { echo "❌ O app não abriu com as bibliotecas instaladas. Me mande as linhas acima."; exit 1; }

echo "→ Criando os atalhos…"
mkdir -p "$(dirname "$BIN")" "$DATA/applications" "$DATA/icons/hicolor/256x256/apps"
"$PYTHON" - "$DIR" "$DIR/app/packaging/ambiluz.sh" "$BIN" <<'PY'
import os, re, sys
folder, source, dest = sys.argv[1:]
text = open(source, encoding="utf-8").read()
text = text.replace("@DIR@", re.sub(r'([\\"$`])', r"\\\1", folder))
with open(dest + ".tmp", "w", encoding="utf-8") as f:
    f.write(text)
os.chmod(dest + ".tmp", 0o755)
os.replace(dest + ".tmp", dest)
PY
cp "$DIR/app/packaging/$ID.png" "$DATA/icons/hicolor/256x256/apps/$ID.png"
( cd "$DIR/app" && "$DIR/venv/bin/python" -m ambiluz.platform.linux.autostart "$BIN" ) > "$DATA/applications/$ID.desktop"
kbuildsycoca6 >/dev/null 2>&1 || true   # o menu do Plasma vê o atalho na hora

echo "✅ AmbiLuz instalado. Abra pelo menu de aplicativos ou com o comando ambiluz."
[[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || echo "   (para usar o comando, ponha ~/.local/bin no PATH)"
if [ "$1" != "--sem-abrir" ]; then
  setsid "$BIN" >/dev/null 2>&1 </dev/null &
fi
