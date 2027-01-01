#!/usr/bin/env bash
# Wubby — Linux uninstaller.
# Removes the current user's installation. Keeps configuration and Spotify
# tokens unless --purge is given. Never uses sudo and never kills processes.
set -euo pipefail

APP_NAME="wubby"
PURGE=0
ASSUME_YES=0

usage() {
  cat <<'EOF'
Wubby — Linux uninstaller

Usage: uninstall.sh [options]

Options:
  --purge   Also remove ~/.config/wubby (saved preferences and
            Spotify authorization tokens). Asks for confirmation unless --yes.
  --yes     Skip the --purge confirmation prompt.
  -h, --help
            Show this help.

By default this script removes:
  ~/.local/bin/wubby
  ~/.local/share/applications/wubby.desktop
  ~/.local/share/icons/hicolor/scalable/apps/wubby.svg
  ~/.config/autostart/wubby.desktop
  ~/.cache/wubby.sock
  ~/.cache/wubby.log

It keeps ~/.config/wubby (preferences and saved Spotify tokens)
unless --purge is given. Backups named wubby.bak.* are left intact.
A running background helper is reported but not terminated.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown option: %s\n\n' "$arg" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "${EUID:-$(id -u)}" -eq 0 ]; then
  printf 'Error: do not run this uninstaller with sudo or as root.\n' >&2
  printf 'It removes files from your own home directory; run it as your normal user.\n' >&2
  exit 1
fi

if [ -z "${HOME:-}" ]; then
  printf 'Error: HOME is not set.\n' >&2
  exit 1
fi

BIN_DIR="$HOME/.local/bin"
TARGET="$BIN_DIR/$APP_NAME"
APPS_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$APPS_DIR/$APP_NAME.desktop"
ICONS_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
ICON_FILE="$ICONS_DIR/$APP_NAME.svg"
AUTOSTART_DIR="$HOME/.config/autostart"
AUTOSTART_FILE="$AUTOSTART_DIR/$APP_NAME.desktop"
CACHE_DIR="$HOME/.cache"
SOCKET_FILE="$CACHE_DIR/$APP_NAME.sock"
LOG_FILE="$CACHE_DIR/$APP_NAME.log"
CONFIG_DIR="$HOME/.config/$APP_NAME"

printf 'Uninstalling Wubby for the current user...\n'

# Report running processes, but never terminate them.
if command -v pgrep >/dev/null 2>&1; then
  running="$(pgrep -f -- "$TARGET" 2>/dev/null || true)"
  if [ -n "$running" ]; then
    printf 'Note: a Wubby process appears to be running (PID(s): %s).\n' \
      "$(printf '%s' "$running" | tr '\n' ' ' | sed 's/[[:space:]]*$//')"
    printf 'It was not stopped. Log out and back in, or stop it manually, if you want it gone now.\n'
  fi
fi

removed_any=0

remove_file() {
  local path="$1"
  local label="$2"
  if [ -e "$path" ] || [ -L "$path" ]; then
    rm -f -- "$path"
    printf 'Removed %s: %s\n' "$label" "$path"
    removed_any=1
  fi
}

remove_file "$TARGET" "application"
remove_file "$DESKTOP_FILE" "desktop launcher"
remove_file "$ICON_FILE" "icon"
remove_file "$AUTOSTART_FILE" "login autostart helper"
remove_file "$SOCKET_FILE" "runtime socket"
remove_file "$LOG_FILE" "runtime log"

if [ -d "$APPS_DIR" ] && command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi

if [ "$removed_any" -eq 0 ]; then
  printf 'No installed files were found for this user.\n'
fi

# --- Handle saved configuration / tokens ------------------------------------
if [ "$PURGE" -eq 1 ]; then
  if [ -e "$CONFIG_DIR" ] || [ -L "$CONFIG_DIR" ]; then
    confirmed=0
    if [ "$ASSUME_YES" -eq 1 ]; then
      confirmed=1
    elif [ -t 0 ]; then
      printf '\n--purge will permanently remove:\n  %s\n' "$CONFIG_DIR"
      printf 'This includes saved Spotify authorization tokens and HUD preferences.\n'
      printf 'Type "yes" to continue: '
      read -r answer || answer=""
      if [ "$answer" = "yes" ]; then
        confirmed=1
      fi
    else
      printf '\nWarning: --purge was requested but no terminal is available for confirmation.\n' >&2
      printf 'Configuration was kept. Re-run with --purge --yes to remove it non-interactively.\n' >&2
    fi

    if [ "$confirmed" -eq 1 ]; then
      case "$CONFIG_DIR" in
        "$HOME"/.config/wubby)
          rm -rf -- "$CONFIG_DIR"
          printf 'Removed configuration and saved credentials: %s\n' "$CONFIG_DIR"
          ;;
        *)
          printf 'Refusing to remove unexpected path: %s\n' "$CONFIG_DIR" >&2
          exit 1
          ;;
      esac
    else
      printf 'Configuration kept at: %s\n' "$CONFIG_DIR"
    fi
  else
    printf 'No configuration directory found at: %s\n' "$CONFIG_DIR"
  fi
else
  if [ -e "$CONFIG_DIR" ] || [ -L "$CONFIG_DIR" ]; then
    printf '\nSaved configuration and Spotify tokens were kept at:\n  %s\n' "$CONFIG_DIR"
    printf 'To remove them too, re-run with --purge (or delete that folder yourself).\n'
  fi
fi

# --- Mention backups that were intentionally not deleted --------------------
shopt -s nullglob
backups=("$TARGET".bak.*)
shopt -u nullglob
if [ "${#backups[@]}" -gt 0 ]; then
  printf '\nBackup copies left in place (not deleted):\n'
  for backup in "${backups[@]}"; do
    printf '  %s\n' "$backup"
  done
fi

printf '\nUninstall complete.\n'
