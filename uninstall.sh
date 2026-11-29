#!/bin/bash
# Remove o AmbiLuz do Mac. Use --tudo para apagar também as configurações (chave da lâmpada).
pkill -f "Resources/app/app.py" 2>/dev/null || true
rm -rf /Applications/AmbiLuz.app
rm -f "$HOME/Library/LaunchAgents/local.ambiluz.app.plist" "$HOME/Library/Logs/AmbiLuz.log" "$HOME/Library/Logs/AmbiLuz.log.1"
if [ "$1" = "--tudo" ]; then
  rm -rf "$HOME/Library/Application Support/AmbiLuz"
  echo "AmbiLuz e configurações removidos."
else
  echo "AmbiLuz removido. As configurações continuam em ~/Library/Application Support/AmbiLuz (use --tudo para apagar)."
fi
