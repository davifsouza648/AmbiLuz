#!/bin/bash
# Instala dependências e cria o AmbiLuz.app (app de barra de menus, sem ícone no Dock)
set -e
cd "$(dirname "$0")"
ROOT="$(pwd)"
[ -d .venv ] || python3 -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q --only-binary=cryptography -r requirements.txt

APP="$ROOT/AmbiLuz.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>AmbiLuz</string>
  <key>CFBundleDisplayName</key><string>AmbiLuz</string>
  <key>CFBundleIdentifier</key><string>local.ambiluz.app</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleExecutable</key><string>AmbiLuz</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSUIElement</key><true/>
  <key>NSScreenCaptureUsageDescription</key><string>O AmbiLuz lê as cores da tela para sincronizar a lâmpada.</string>
</dict></plist>
PLIST
cat > "$APP/Contents/MacOS/AmbiLuz" <<SH
#!/bin/bash
cd "$ROOT"
exec "$ROOT/.venv/bin/python" "$ROOT/app.py" >> "$ROOT/ambiluz.log" 2>&1
SH
chmod +x "$APP/Contents/MacOS/AmbiLuz" setup_bulb.command
echo "✅ Instalado. Próximo passo: dê dois cliques em setup_bulb.command para configurar a lâmpada."
