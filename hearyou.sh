#!/data/data/com.termux/files/usr/bin/bash
# HEARYOU для Termux: установка / обновление / запуск.
#
#   bash hearyou.sh install   - создать ~/hearyou и скачать скрипт с GitHub
#   bash hearyou.sh update    - скачать свежую версию поверх
#   bash hearyou.sh run       - запустить (звук + Termux:X11)
#   bash hearyou.sh           - то же, что run (если скрипт не скачан -
#                               сначала скачает)

set -e

DIR="$HOME/hearyou"
URL="https://raw.githubusercontent.com/ClarkFw/p2p/main/hearyou_single.py"
SRC="$DIR/hearyou_single.py"

need_pkgs() {
  echo "[*] Ставлю недостающие пакеты (один раз)..."
  for p in python wget curl pulseaudio termux-api x11-repo sdl2 sdl2-image \
           sdl2-mixer sdl2-ttf termux-x11-nightly tur-repo; do
    pkg install -y "$p" || echo "[!] $p не поставился (не критично)"
  done
  pkg install -y python-kivy 2>/dev/null || pip install filetype
}

do_install() {
  mkdir -p "$DIR"
  echo "[*] Качаю HEARYOU в $DIR ..."
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$URL" -o "$SRC.new" || { echo "[!] Скачивание не удалось"; exit 1; }
  else
    busybox wget -q -O "$SRC.new" "$URL" 2>/dev/null \
      || app_fetch "$URL" "$SRC.new" 2>/dev/null \
      || { echo "[!] Скачивание не удалось. Проверь интернет и повтори."; exit 1; }
  fi
  mv "$SRC.new" "$SRC"
  echo "[OK] Скрипт: $SRC ($(wc -l < "$SRC") строк)"
}

do_run() {
  [ -f "$SRC" ] || do_install
  command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock
  # звук: динамик и микрофон через OpenSL ES (Android 15 и ниже)
  pulseaudio --start \
    --load="module-sles-sink" \
    --load="module-sles-source" \
    --exit-idle-time=-1 2>/dev/null || echo "[!] pulseaudio не стартовал"
  # экран: Termux:X11
  if command -v termux-x11 >/dev/null 2>&1; then
    termux-x11 :0 >/dev/null 2>&1 &
  fi
  sleep 1
  export DISPLAY=:0
  echo "[*] Запускаю HEARYOU... (окно - в приложении Termux:X11)"
  cd "$DIR"
  exec python "$SRC"
}

case "${1:-run}" in
  install) need_pkgs; do_install ;;
  update)  do_install; echo "[OK] Обновлено. Запуск: bash hearyou.sh run" ;;
  run)     do_run ;;
  *) echo "Использование: bash hearyou.sh [install|update|run]" ;;
esac
