#!/bin/bash
# Instala o AmbiLuz em /Applications. O app leva o próprio código e as dependências,
# então a pasta do projeto pode ser apagada depois. As configurações ficam em
# ~/Library/Application Support/AmbiLuz e sobrevivem a reinstalações.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="${AMBILUZ_APP:-/Applications/AmbiLuz.app}"
RES="$APP/Contents/Resources"
DATA="$HOME/Library/Application Support/AmbiLuz"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  echo "❌ Preciso do Python 3.9 ou mais novo (python.org ou Homebrew)."; exit 1
fi

# Fecha o AmbiLuz se estiver aberto
pkill -f "Resources/app/app.py" 2>/dev/null && sleep 1 || true

# Traz a configuração da versão antiga, que guardava tudo na pasta do projeto
mkdir -p "$DATA"; chmod 700 "$DATA"
for f in config.json devices.json tinytuya.json; do
  if [ -f "$SRC/$f" ] && [ ! -f "$DATA/$f" ]; then
    cp "$SRC/$f" "$DATA/$f"; chmod 600 "$DATA/$f"
    echo "   configuração $f copiada para $DATA"
  fi
done

echo "→ Montando ${APP}…"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES/app"
cp -R "$SRC/app.py" "$SRC/setup_bulb.py" "$SRC/ambiluz" "$RES/app/"
find "$RES/app" -name __pycache__ -prune -exec rm -rf {} +

echo "→ Instalando dependências (leva um minuto)…"
python3 -m venv "$RES/venv"
"$RES/venv/bin/pip" install -q --disable-pip-version-check --upgrade pip
"$RES/venv/bin/pip" install -q --disable-pip-version-check --only-binary=cryptography -r "$SRC/requirements.txt"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>AmbiLuz</string>
  <key>CFBundleDisplayName</key><string>AmbiLuz</string>
  <key>CFBundleIdentifier</key><string>local.ambiluz.app</string>
  <key>CFBundleVersion</key><string>1.1</string>
  <key>CFBundleShortVersionString</key><string>1.1</string>
  <key>CFBundleExecutable</key><string>AmbiLuz</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSUIElement</key><true/>
  <key>NSScreenCaptureUsageDescription</key><string>O AmbiLuz lê as cores da tela para sincronizar a lâmpada.</string>
</dict></plist>
PLIST

cat > "$APP/Contents/MacOS/AmbiLuz" <<'SH'
#!/bin/bash
R="$(cd "$(dirname "$0")/../Resources" && pwd)"
LOG="$HOME/Library/Logs/AmbiLuz.log"
mkdir -p "$HOME/Library/Logs"
# não deixa o log crescer sem limite
if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 1048576 ]; then mv -f "$LOG" "$LOG.1"; fi
cd "$R/app"
exec "$R/venv/bin/python" "$R/app/app.py" >> "$LOG" 2>&1
SH

cat > "$RES/setup_bulb.command" <<'SH'
#!/bin/bash
R="$(cd "$(dirname "$0")" && pwd)"
cd "$R/app"
"$R/venv/bin/python" setup_bulb.py
echo; read -n 1 -s -r -p "Pressione qualquer tecla para fechar…"
SH
chmod +x "$APP/Contents/MacOS/AmbiLuz" "$RES/setup_bulb.command"

# Atualiza o caminho do "abrir ao iniciar o Mac", se estiver ativo
AGENT="$HOME/Library/LaunchAgents/local.ambiluz.app.plist"
[ -f "$AGENT" ] && /usr/libexec/PlistBuddy -c "Set :ProgramArguments:2 $APP" "$AGENT" 2>/dev/null || true

echo "✅ AmbiLuz instalado em $APP"
if "$RES/venv/bin/python" -c "import sys; sys.path.insert(0, '$RES/app'); from ambiluz import config; sys.exit(not config.is_configured(config.load()))"; then
  echo "   A lâmpada já está configurada. Abrindo o app (💡 na barra de menus)…"
else
  echo "   Abrindo o assistente para configurar a lâmpada…"
  open -a Terminal "$RES/setup_bulb.command"
fi
open "$APP"
