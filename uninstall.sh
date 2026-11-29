#!/bin/bash
# Remove o AmbiLuz do Mac. Use --tudo para apagar também as configurações (chaves das lâmpadas).
pkill -f "AmbiLuz.app/Contents/MacOS/AmbiLuz" 2>/dev/null || true
rm -rf /Applications/AmbiLuz.app
rm -f "$HOME/Library/LaunchAgents/local.ambiluz.app.plist" "$HOME/Library/Logs/AmbiLuz.log" "$HOME/Library/Logs/AmbiLuz.log.1"
tccutil reset ScreenCapture local.ambiluz.app >/dev/null 2>&1 || true
if [ "$1" = "--tudo" ]; then
  rm -rf "$HOME/Library/Application Support/AmbiLuz"
  echo "AmbiLuz e configurações removidos."
else
  echo "AmbiLuz removido. As configurações continuam em ~/Library/Application Support/AmbiLuz (use --tudo para apagar)."
fi
