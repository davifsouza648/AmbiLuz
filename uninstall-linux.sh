#!/bin/bash
# Remove o AmbiLuz do Linux. Use --tudo para apagar também as configurações (chaves das lâmpadas).
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}"
BIN="$HOME/.local/bin/ambiluz"
ID=local.ambiluz.app
if [ -x "$BIN" ]; then   # fecha e espera as lâmpadas voltarem à luz normal
  for _ in 1 2 3 4 5 6 7 8 9 10; do "$BIN" --sair >/dev/null 2>&1 || break; sleep 1; done
fi
rm -rf "$DATA/ambiluz" "$STATE/ambiluz"
rm -f "$BIN" "$DATA/applications/$ID.desktop" "$DATA/icons/hicolor/256x256/apps/$ID.png" "$CONF/autostart/$ID.desktop"
kbuildsycoca6 >/dev/null 2>&1 || true
if [ "$1" = "--tudo" ]; then
  rm -rf "$CONF/ambiluz"
  echo "AmbiLuz e configurações removidos."
else
  echo "AmbiLuz removido. As configurações continuam em $CONF/ambiluz (use --tudo para apagar)."
fi
