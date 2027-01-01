#!/usr/bin/env bash
# Wubby — Linux (X11) installer.
# Installs for the current user only. Never installs packages and never uses sudo.
set -euo pipefail

APP_NAME="wubby"
INSTALL_DESKTOP=1
INSTALL_AUTOSTART=1
CHECK_ONLY=0

usage() {
  cat <<'EOF'
Wubby — Linux installer (X11)

Usage: install.sh [options]

Options:
  --check          Check dependencies and exit without installing
  --no-desktop     Do not install the application-menu launcher or icon
  --no-autostart   Do not install the login autostart helper or start the
                   background helper now (the Win+Alt+M shortcut then works
                   after you launch Wubby yourself)
  -h, --help       Show this help

This script installs only for the current user:
  ~/.local/bin/wubby
  ~/.local/share/applications/wubby.desktop  (unless --no-desktop)
  ~/.local/share/icons/hicolor/scalable/apps/wubby.svg
                                                         (unless --no-desktop)
  ~/.config/autostart/wubby.desktop          (unless --no-autostart)

The autostart helper listens for the built-in Win+Alt+M shortcut
(Super+Alt+M) and starts hidden; it does not show the HUD until you press
the shortcut. In an X11 session the installer also starts that hidden helper
immediately so the shortcut works without logging out.

It does not run sudo, install packages or change system configuration.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --check) CHECK_ONLY=1 ;;
    --no-desktop) INSTALL_DESKTOP=0 ;;
    --no-autostart) INSTALL_AUTOSTART=0 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown option: %s\n\n' "$arg" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "${EUID:-$(id -u)}" -eq 0 ]; then
  printf 'Error: do not run this installer with sudo or as root.\n' >&2
  printf 'It installs into your own home directory; run it as your normal user.\n' >&2
  exit 1
fi

if [ -z "${HOME:-}" ]; then
  printf 'Error: HOME is not set.\n' >&2
  exit 1
fi

BIN_DIR="$HOME/.local/bin"
TARGET="$BIN_DIR/$APP_NAME"
APPS_DIR="$HOME/.local/share/applications"
ICONS_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
DESKTOP_FILE="$APPS_DIR/$APP_NAME.desktop"
ICON_FILE="$ICONS_DIR/$APP_NAME.svg"
AUTOSTART_DIR="$HOME/.config/autostart"
AUTOSTART_FILE="$AUTOSTART_DIR/$APP_NAME.desktop"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
SRC="$REPO_ROOT/src/$APP_NAME.py"
ICON_SRC="$REPO_ROOT/assets/wubby.svg"

printf 'Checking Wubby dependencies...\n'

missing=()
warnings=()
optional_notes=()

# --- Python and PyQt5 -------------------------------------------------------
if ! command -v python3 >/dev/null 2>&1; then
  missing+=("python3 (Python 3.8 or newer)")
else
  if ! python3 - <<'PY' >/dev/null 2>&1
import sys
raise SystemExit(0 if sys.version_info >= (3, 8) else 1)
PY
  then
    missing+=("Python 3.8 or newer (found: $(python3 --version 2>&1))")
  fi
  if ! python3 - <<'PY' >/dev/null 2>&1
import PyQt5.QtCore
import PyQt5.QtGui
import PyQt5.QtNetwork
import PyQt5.QtWidgets
PY
  then
    missing+=("PyQt5 Python modules (QtCore, QtGui, QtNetwork, QtWidgets)")
  fi
  if ! python3 - <<'PY' >/dev/null 2>&1
import ctypes
ctypes.CDLL("libX11.so.6")
PY
  then
    missing+=("libX11 (X11 client library, needed for the Win+Alt+M shortcut)")
  fi
fi

# --- Required command-line tools -------------------------------------------
while IFS=: read -r cmd label; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    missing+=("$label")
  fi
done <<'TOOLS'
playerctl:playerctl (MPRIS playback control)
wmctrl:wmctrl (X11 window management)
xdotool:xdotool (X11 window helper)
xprop:xprop (X11 window properties)
pgrep:pgrep (process check, from procps)
spotify:spotify (Spotify desktop client command)
TOOLS

# --- Session warnings -------------------------------------------------------
if [ "${XDG_SESSION_TYPE:-}" = "wayland" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
  warnings+=("Wayland session detected. This release supports X11 only and relies on X11 utilities (wmctrl, xdotool, xprop). Log in to an X11 session before launching the HUD.")
fi
if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
  warnings+=("No graphical session was detected in this shell. You can install now, but launch the HUD from your X11 desktop session.")
fi

# --- Optional extras --------------------------------------------------------
if ! command -v cava >/dev/null 2>&1; then
  optional_notes+=("cava not found (optional) — the visualizer will use activity bars instead of audio-reactive bars.")
fi
if command -v fc-list >/dev/null 2>&1; then
  if ! fc-list : family 2>/dev/null | grep -qi "Ubuntu Sans"; then
    optional_notes+=("Ubuntu Sans font not found (optional) — the HUD will fall back to your default font.")
  fi
fi

for note in "${warnings[@]}"; do
  printf 'Warning: %s\n' "$note" >&2
done
for note in "${optional_notes[@]}"; do
  printf 'Optional: %s\n' "$note"
done

if [ "${#missing[@]}" -gt 0 ]; then
  printf '\nMissing required dependencies:\n' >&2
  for item in "${missing[@]}"; do
    printf '  - %s\n' "$item" >&2
  done
  cat >&2 <<'EOF'

Install hints (package names can vary by distribution; run these yourself):
  Debian / Ubuntu / Linux Mint:
    sudo apt install python3 python3-pyqt5 libx11-6 playerctl wmctrl xdotool x11-utils procps
  Fedora:
    sudo dnf install python3 python3-qt5 libX11 playerctl wmctrl xdotool xprop procps-ng
  Arch Linux:
    sudo pacman -S python python-pyqt5 libx11 playerctl wmctrl xdotool xorg-xprop procps-ng

You also need the Spotify desktop client for Linux, installed so that the
`spotify` command is on your PATH and exposes MPRIS.

This installer does not install packages or run sudo for you.
EOF
  exit 1
fi

printf 'All required dependencies were found.\n'

if [ "$CHECK_ONLY" -eq 1 ]; then
  exit 0
fi

# --- Source sanity check ----------------------------------------------------
if [ ! -f "$SRC" ]; then
  printf 'Error: application source not found: %s\n' "$SRC" >&2
  exit 1
fi
if [ "$INSTALL_DESKTOP" -eq 1 ] && [ ! -f "$ICON_SRC" ]; then
  printf 'Error: application icon not found: %s\n' "$ICON_SRC" >&2
  exit 1
fi

# --- Install application ----------------------------------------------------
printf '\nInstalling Wubby for the current user...\n'
mkdir -p -- "$BIN_DIR"

if [ -e "$TARGET" ]; then
  if cmp -s -- "$SRC" "$TARGET"; then
    printf 'Existing copy matches this release; leaving it in place: %s\n' "$TARGET"
  else
    backup="$TARGET.bak.$(date +%Y%m%d-%H%M%S)"
    cp -p -- "$TARGET" "$backup"
    printf 'Backed up existing file to: %s\n' "$backup"
    install -m 0755 -- "$SRC" "$TARGET"
    printf 'Installed: %s\n' "$TARGET"
  fi
else
  install -m 0755 -- "$SRC" "$TARGET"
  printf 'Installed: %s\n' "$TARGET"
fi

if ! cmp -s -- "$SRC" "$TARGET"; then
  printf 'Error: installed file does not match the source file.\n' >&2
  exit 1
fi

# --- Desktop launcher and icon ---------------------------------------------
if [ "$INSTALL_DESKTOP" -eq 1 ]; then
  mkdir -p -- "$APPS_DIR" "$ICONS_DIR"
  install -m 0644 -- "$ICON_SRC" "$ICON_FILE"

  tmp_desktop="$(mktemp "${TMPDIR:-/tmp}/wubby-desktop.XXXXXX")"
  trap 'rm -f -- "$tmp_desktop"' EXIT
  cat > "$tmp_desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Wubby
GenericName=Music Controller
Comment=Smoked-glass Spotify controller for Linux (X11)
Exec="$TARGET" --toggle
Icon=$ICON_FILE
Terminal=false
Categories=AudioVideo;Audio;Player;
StartupNotify=false
Actions=OpenSpotify;

[Desktop Action OpenSpotify]
Name=Open Spotify
Exec="$TARGET" --spotify
EOF
  install -m 0644 -- "$tmp_desktop" "$DESKTOP_FILE"
  rm -f -- "$tmp_desktop"
  trap - EXIT

  printf 'Installed desktop launcher: %s\n' "$DESKTOP_FILE"
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
  fi
else
  printf 'Skipped desktop launcher and icon (--no-desktop).\n'
fi

# --- Login autostart + current-session background helper --------------------
if [ "$INSTALL_AUTOSTART" -eq 1 ]; then
  mkdir -p -- "$AUTOSTART_DIR"
  tmp_autostart="$(mktemp "${TMPDIR:-/tmp}/wubby-autostart.XXXXXX")"
  trap 'rm -f -- "$tmp_autostart"' EXIT
  cat > "$tmp_autostart" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Wubby Background Helper
Comment=Listens for the Win+Alt+M shortcut and toggles the Wubby HUD
Exec="$TARGET" --daemon --hidden
Icon=wubby
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF
  install -m 0644 -- "$tmp_autostart" "$AUTOSTART_FILE"
  rm -f -- "$tmp_autostart"
  trap - EXIT
  printf 'Installed login autostart helper: %s\n' "$AUTOSTART_FILE"

  if [ -z "${DISPLAY:-}" ]; then
    printf 'No X11 display detected; the background helper will start at your next X11 login.\n'
  elif [ "${XDG_SESSION_TYPE:-}" = "wayland" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
    printf 'Wayland session detected; the built-in Win+Alt+M shortcut needs X11 and will start at an X11 login.\n'
  else
    if start_message="$("$TARGET" --start-helper 2>&1)"; then
      printf '%s\n' "$start_message"
    else
      printf 'Warning: could not start the background helper automatically.\n' >&2
      printf 'Launch Wubby once from the menu or run: %s --toggle\n' "$TARGET" >&2
      if [ -n "$start_message" ]; then
        printf '%s\n' "$start_message" >&2
      fi
    fi
  fi
else
  printf 'Skipped login autostart helper (--no-autostart).\n'
fi

# --- Finish -----------------------------------------------------------------
case ":${PATH:-}:" in
  *":$BIN_DIR:"*) ;;
  *)
    printf '\nNote: %s is not currently in your PATH.\n' "$BIN_DIR"
    printf 'Use the full path shown below, or add this line to your shell startup file yourself:\n'
    printf '  export PATH="$HOME/.local/bin:$PATH"\n'
    ;;
esac

cat <<EOF

Done. Next steps:
  1. Press Win+Alt+M (Super+Alt+M) to show or hide the HUD.
     Wubby registers this shortcut automatically while its background helper
     is running; no manual keyboard-shortcut setup is needed. You can also
     choose "Wubby" from your application menu or run:
       $TARGET --toggle
  2. If another application already owns Win+Alt+M, Wubby logs a warning in
     ~/.cache/wubby.log. Free that shortcut, or bind $TARGET --toggle
     manually in your desktop's custom shortcut settings.
  3. Optional Spotify Web API features (playlists, Liked Songs, Connect devices)
     need your own free Spotify Developer app. Open the top pill in the HUD and
     choose "Connect Spotify...", or run:
       $TARGET --auth
     Illustrated setup guide: $REPO_ROOT/docs/spotify-developer-setup.md
  4. Uninstall from the repository folder:
       $REPO_ROOT/installer/linux/uninstall.sh
EOF
