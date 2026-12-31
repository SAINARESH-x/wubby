# Installation (Linux)

Spotify Cyber HUD v0.1.0 is a **Linux (X11) beta**, distributed as source with a user-level install script. There are no prebuilt binary packages (no AppImage, `.deb`, `.rpm`, Flatpak or Snap) in this release.

## Supported environment

- **Session:** X11. The HUD uses X11 desktop tools (`wmctrl`, `xdotool`, `xprop`) to keep the panel above other windows, show it on all virtual desktops and manage the native Spotify window. **Wayland is not supported or tested.**
- **Tested on:** Linux Mint 22.3, KDE Plasma 5.27.12 on X11.
  - Python 3.12.3, PyQt5 5.15.10 (Qt 5.15.13)
  - playerctl 2.4.1, wmctrl 1.07, xdotool 3.20160805.1, xprop 1.2.6, procps 4.0.4
  - cava 0.7.4 (optional) and Ubuntu Sans font installed
- Other X11 desktop environments and distributions are untested. Window-management behaviour can vary between window managers.

## Dependencies

### Required

| Dependency | Why it is needed |
| --- | --- |
| Python 3.8+ | Runs the application (tested on Python 3.12) |
| PyQt5 5.15+ | The HUD's Qt 5 interface (including `QtNetwork` for album artwork) |
| Spotify desktop client | Playback source; must provide the `spotify` command and MPRIS |
| `playerctl` | Reads MPRIS metadata and sends play/pause/next/previous/seek/volume/shuffle/repeat commands |
| `wmctrl` | X11 window management (keep HUD above other windows; manage the native Spotify window) |
| `xdotool` | X11 helper (show HUD on all desktops; minimise the native Spotify window) |
| `xprop` | Reads X11 window state properties |
| `pgrep` (from `procps`) | Checks whether the Spotify process is running |

### Optional

| Dependency | Effect when missing |
| --- | --- |
| `cava` | The visualizer falls back to simulated activity bars instead of audio-reactive bars. When present, it reads the default PulseAudio/PipeWire monitor. |
| Ubuntu Sans font | The interface falls back to your default system font. |
| Internet connection | Needed for album artwork not available locally, LRCLIB lyrics, and all optional Spotify Web API features. Basic controls still work offline. |
| Your own Spotify Developer app | Needed only for playlist browsing, Liked Songs, playlist editing and Connect device switching. See [Spotify Developer setup](spotify-developer-setup.md). |

### Install dependencies yourself

The installer detects missing dependencies and prints clear messages, but **it never installs packages and never runs `sudo`**.

**Debian / Ubuntu / Linux Mint**

```bash
sudo apt install python3 python3-pyqt5 playerctl wmctrl xdotool x11-utils procps
# optional extras
sudo apt install cava fonts-ubuntu
```

`x11-utils` provides `xprop`; `procps` provides `pgrep`.

**Fedora** (package names can vary between releases)

```bash
sudo dnf install python3 python3-qt5 playerctl wmctrl xdotool xprop procps-ng
# optional
sudo dnf install cava
```

**Arch Linux**

```bash
sudo pacman -S python python-pyqt5 playerctl wmctrl xdotool xorg-xprop procps-ng
# optional
sudo pacman -S cava
```

Install the **Spotify desktop client for Linux** from Spotify's official Linux download page and make sure the `spotify` command is on your `PATH` and exposes MPRIS. Other packaging formats (Snap, Flatpak) are untested with this HUD.

## Install

```bash
git clone https://github.com/SAINARESH-x/spotify-cyber-hud.git
cd spotify-cyber-hud
./installer/linux/install.sh
```

You can check dependencies without installing anything:

```bash
./installer/linux/install.sh --check
```

### What the installer does

For the current user only (no root):

1. Checks Python, PyQt5 and the required commands, and warns if a Wayland session is detected or no graphical session is visible.
2. Installs the application to `~/.local/bin/spotify-cyber-hud` (mode `0755`) and verifies the installed file matches the source byte-for-byte.
   - If a different file already exists at that path, it is first copied to `~/.local/bin/spotify-cyber-hud.bak.<timestamp>`.
   - If the existing file is identical, it is left in place.
3. Unless `--no-desktop` is given, installs:
   - `~/.local/share/applications/spotify-cyber-hud.desktop`
   - `~/.local/share/icons/hicolor/scalable/apps/spotify-cyber-hud.svg`
   - Refreshes the desktop database with `update-desktop-database` if available.
4. Prints next steps. If `~/.local/bin` is not in your `PATH`, it tells you how to add it; it does not edit your shell configuration.

Installer options:

| Option | Effect |
| --- | --- |
| `--check` | Run dependency checks and exit without installing |
| `--no-desktop` | Skip the application-menu launcher and icon |
| `--help` | Show usage |

## First launch

```bash
~/.local/bin/spotify-cyber-hud --toggle
```

Or launch **Spotify Cyber HUD** from your application menu. The first `--toggle` starts a background helper (`--daemon`), shows the HUD, and starts Spotify if no MPRIS session is available. Logs from the helper are appended to `~/.cache/spotify-cyber-hud.log`.

You can also run `~/.local/bin/spotify-cyber-hud` directly in a terminal to keep it in the foreground while debugging.

## Configure a global shortcut

The HUD does **not** register a system-wide shortcut itself. Bind your desktop's custom shortcut to:

```text
~/.local/bin/spotify-cyber-hud --toggle
```

- **KDE Plasma (tested):** System Settings → Shortcuts → Custom → Edit → New → Global Shortcut → Command or Script.
- **GNOME:** Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts.
- Other desktops have an equivalent custom-shortcut setting.

Pressing the shortcut toggles the HUD. If the helper is not running yet, the first press starts it.

## Optional Spotify Web API connection

Without credentials, the HUD controls playback through MPRIS and shows track/artist/album/artwork. To add playlists, Liked Songs, playlist editing and Connect device switching:

1. Follow [Spotify Developer setup](spotify-developer-setup.md) to create a personal app and register `http://127.0.0.1:8888/callback`.
2. Open the HUD, click the top pill and choose **Connect Spotify…**, or run:

   ```bash
   ~/.local/bin/spotify-cyber-hud --auth
   ```

3. Paste your **Client ID** (never a Client Secret). Complete authorization in the browser window that opens.

To disconnect and remove the stored tokens:

```bash
~/.local/bin/spotify-cyber-hud --disconnect
```

## Configuration and data locations

All paths are created by the application itself when needed, with restrictive permissions.

| Path | Purpose | Permissions |
| --- | --- | --- |
| `~/.config/spotify-cyber-hud/auth.json` | Optional OAuth Client ID, tokens and profile summary | `0600` file in `0700` directory |
| `~/.config/spotify-cyber-hud/state.json` | HUD preferences (recent playlists, visualizer toggle) | `0600` file in `0700` directory |
| `~/.cache/spotify-cyber-hud.sock` | Local control socket for `--toggle`, `--spotify`, `--disconnect` | `0600` |
| `~/.cache/spotify-cyber-hud.log` | Output from the background helper when started with `--toggle` | User-owned |

Never share `auth.json` or `state.json`; see [Troubleshooting](troubleshooting.md) and [Architecture](architecture.md).

## Updating

This release has no built-in updater. To update from source:

```bash
cd spotify-cyber-hud
git pull
./installer/linux/install.sh
```

The running helper keeps using the old code until it is restarted (log out and back in, or stop the helper process and launch the HUD again). Your configuration and authorization are preserved.

## Uninstall

From the clone of the repository:

```bash
./installer/linux/uninstall.sh
```

This removes the application, desktop entry, icon and runtime cache files (`spotify-cyber-hud.sock` and `spotify-cyber-hud.log`). Your configuration directory `~/.config/spotify-cyber-hud` (preferences and saved Spotify tokens) is **kept** by default.

To remove configuration and tokens as well:

```bash
./installer/linux/uninstall.sh --purge
```

`--purge` asks you to type `yes`; use `--purge --yes` for non-interactive use. The script never kills a running HUD process; if one is still running, log out and back in afterwards. Backup binaries named `spotify-cyber-hud.bak.*` are left in place and listed by the uninstaller.
