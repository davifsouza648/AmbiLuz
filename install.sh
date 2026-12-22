#!/bin/bash
# Gera o AmbiLuz.app autônomo (Python e dependências dentro do app) e instala em /Applications.
# Depois de instalado, a pasta do projeto pode ser apagada. As configurações ficam em
# ~/Library/Application Support/AmbiLuz e sobrevivem a reinstalações.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="${AMBILUZ_APP:-/Applications/AmbiLuz.app}"
DATA="$HOME/Library/Application Support/AmbiLuz"
BUILD="$SRC/.build"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  echo "❌ Para gerar o app preciso do Python 3.9 ou mais novo (python.org ou Homebrew)."; exit 1
fi

echo "→ Preparando o ambiente de build…"
mkdir -p "$BUILD"
[ -x "$BUILD/venv/bin/python" ] || python3 -m venv "$BUILD/venv"
"$BUILD/venv/bin/pip" install -q --disable-pip-version-check --upgrade pip
"$BUILD/venv/bin/pip" install -q --disable-pip-version-check --only-binary=cryptography \
  -r "$SRC/requirements-macos.txt" py2app pillow

echo "→ Desenhando o ícone…"
"$BUILD/venv/bin/python" "$SRC/packaging/make_icon.py" "$BUILD/AmbiLuz.icns"

echo "→ Empacotando o app (leva um ou dois minutos)…"
rm -rf "$BUILD/dist" "$BUILD/bdist"
( cd "$SRC/packaging" && "$BUILD/venv/bin/python" setup.py py2app \
    --dist-dir "$BUILD/dist" --bdist-base "$BUILD/bdist" > "$BUILD/py2app.log" 2>&1 ) \
  || { echo "❌ O py2app falhou. Detalhes em $BUILD/py2app.log"; exit 1; }
codesign --force --deep --sign - "$BUILD/dist/AmbiLuz.app" 2>/dev/null \
  || echo "   (aviso: não consegui assinar o app; ele deve funcionar mesmo assim)"

# Traz a configuração da versão 1.0, que guardava tudo na pasta do projeto
mkdir -p "$DATA"; chmod 700 "$DATA"
for f in config.json devices.json tinytuya.json; do
  if [ -f "$SRC/$f" ] && [ ! -f "$DATA/$f" ]; then
    cp "$SRC/$f" "$DATA/$f"; chmod 600 "$DATA/$f"
    echo "   configuração $f copiada para $DATA"
  fi
done

echo "→ Instalando em ${APP}…"
pkill -f "AmbiLuz.app/Contents/MacOS/AmbiLuz" 2>/dev/null || true
pkill -f "Resources/app/app.py" 2>/dev/null || true   # versão 1.x
sleep 1
rm -rf "$APP"
ditto "$BUILD/dist/AmbiLuz.app" "$APP"
# o app novo tem outra assinatura: limpa a permissão antiga de Gravação de Tela para o macOS perguntar de novo
tccutil reset ScreenCapture local.ambiluz.app >/dev/null 2>&1 || true

# Atualiza o caminho do "abrir ao iniciar o Mac", se estiver ativo
AGENT="$HOME/Library/LaunchAgents/local.ambiluz.app.plist"
[ -f "$AGENT" ] && /usr/libexec/PlistBuddy -c "Set :ProgramArguments:2 $APP" "$AGENT" 2>/dev/null || true

echo "✅ AmbiLuz instalado em $APP ($(du -sh "$APP" | cut -f1))"
echo "   Na primeira vez, libere a Gravação de Tela e a Rede Local quando o macOS pedir."
open "$APP"
