#!/bin/bash
# Abre o AmbiLuz instalado. --sair fecha o que estiver aberto; --reinstalar refaz a instalação.
DIR="@DIR@"
if [ "$1" = "--reinstalar" ]; then exec bash "$DIR/app/install-linux.sh"; fi
PY="$DIR/venv/bin/python"
# Uma atualização do sistema que troca a versão do Python deixa as bibliotecas do app para trás
VERSION="$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [ -z "$VERSION" ] || [ ! -d "$DIR/venv/lib/python$VERSION/site-packages/tinytuya" ]; then
  [ "$1" = "--sair" ] && exit 1   # não há o que fechar, e o instalador não pode parar num aviso
  MSG="O Python do sistema foi atualizado e o AmbiLuz precisa ser reinstalado. As suas lâmpadas e ajustes continuam salvos. Rode num terminal:

ambiluz --reinstalar"
  echo "$MSG" >&2
  [ -t 2 ] || kdialog --title AmbiLuz --sorry "$MSG" 2>/dev/null || notify-send AmbiLuz "$MSG" 2>/dev/null
  exit 1
fi
AMBILUZ_LAUNCHER="$(readlink -f "$0")"; export AMBILUZ_LAUNCHER
exec "$PY" "$DIR/app/app_linux.py" "$@"
