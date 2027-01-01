# Installation (Linux)

Wubby v0.3.0 is a **Linux (X11) beta**, distributed as source with a user-level install script. There are no prebuilt binary packages (no AppImage, `.deb`, `.rpm`, Flatpak or Snap) in this release.

## Supported environment

- **Session:** X11. The HUD uses X11 desktop tools (`wmctrl`, `xdotool`, `xprop`) to keep the panel above other windows, show it on all virtual desktops and manage the native Spotify window. The built-in `Win+Alt+M` global shortcut uses the system `libX11` library. **Wayland is not supported or tested.**
- **Tested on:** Linux Mint 22.3, KDE Plasma 5.27.12 on X11.
  - Python 3.12.3, PyQt5 5.15.10 (Qt 5.15.13)
  - playerctl 2.4.1, wmctrl 1.07, xdotool 3.20160805.1, xprop 1.2.6, procps 4.0.4
  - cava 0.7.4 (optional) and Ubuntu Sans font installed
  - The built-in `Win+Alt+M` show/hide shortcut and hidden autostart helper were verified under a nested X11 server (Xephyr) with isolated installer tests.
- Other X11 desktop environments and distributions are untested. Window-management behaviour can vary between window managers.

## Dependencies

### Required

| Dependency | Why it is needed |
| --- | --- |
| Python 3.8+ | Runs the application (tested on Python 3.12) |
| PyQt5 5.15+ | The HUD's Qt 5 interface (including `QtNetwork` for album artwork) |
| `libX11` (system library) | X11 client library, loaded with Python's standard-library `ctypes` for the built-in `Win+Alt+M` shortcut. No extra Python package is needed. |
| Spotify desktop client | Playback source; must provide the `spotify` command and MPRIS |
| `playerctl` | Reads MPRIS metadata and sends play/pause/next/previous/seek/volume/shuffle/repeat commands |
| `wmctrl` | X11 window management (keep HUD above other windows; manage the native Spotify window) |
| `xdotool` | X11 helper (show HUD on all desktops; minimise the native Spotify window) |
| `xprop` | Reads X11 window state properties |
| `pgrep` (from `procps`) | Checks whether the Spotify process is running |

`libX11` is already installed on X11 desktops and is normally pulled in by PyQt5's X11 dependencies. On Debian/Ubuntu/Mint the package is `libx11-6`, on Fedora `libX11`, and on Arch Linux `libx11`.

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
sudo apt install python3 python3-pyqt5 libx11-6 playerctl wmctrl xdotool x11-utils procps
# optional extras
sudo apt install cava fonts-ubuntu
```

`x11-utils` provides `xprop`; `procps` provides `pgrep`; `libx11-6` provides the `libX11` library (normally already present on X11 desktops).

**Fedora** (package names can vary between releases)

```bash
sudo dnf install python3 python3-qt5 libX11 playerctl wmctrl xdotool xprop procps-ng
# optional
sudo dnf install cava
```

**Arch Linux**

```bash
sudo pacman -S python python-pyqt5 libx11 playerctl wmctrl xdotool xorg-xprop procps-ng
# optional
sudo pacman -S cava
```

Install the **Spotify desktop client for Linux** from Spotify's official Linux download page and make sure the `spotify` command is on your `PATH` and exposes MPRIS. Other packaging formats (Snap, Flatpak) are untested with this HUD.

## Install

```bash
git clone https://github.com/SAINARESH-x/wubby.git
cd wubby
./installer/linux/install.sh
```

You can check dependencies without installing anything:

```bash
./installer/linux/install.sh --check
```

### What the installer does

For the current user only (no root):

1. Checks Python, PyQt5, `libX11` and the required commands, and warns if a Wayland session is detected or no graphical session is visible.
2. Installs the application to `~/.local/bin/wubby` (mode `0755`) and verifies the installed file matches the source byte-for-byte.
   - If a different file already exists at that path, it is first copied to `~/.local/bin/wubby.bak.<timestamp>`.
   - If the existing file is identical, it is left in place.
3. Unless `--no-desktop` is given, installs:
   - `~/.local/share/applications/wubby.desktop`
   - `~/.local/share/icons/hicolor/scalable/apps/wubby.svg`
   - Refreshes the desktop database with `update-desktop-database` if available.
4. Unless `--no-autostart` is given, installs `~/.config/autostart/wubby.desktop`. At future X11 logins this starts the hidden background helper, which registers the built-in `Win+Alt+M` shortcut and does not show the HUD until you press the shortcut.
5. In a current X11 session, starts that hidden background helper immediately (`wubby --start-helper`) so `Win+Alt+M` works without logging out. If the helper is already running, it is left alone.
   - On Wayland, or if no X11 display is visible from the installer shell, the autostart file is still installed and the helper starts at the next X11 login. Wubby shows the shortcut conflict warning in `~/.cache/wubby.log` if needed.
6. Prints next steps. If `~/.local/bin` is not in your `PATH`, it tells you how to add it; it does not edit your shell configuration.

Installer options:

| Option | Effect |
| --- | --- |
| `--check` | Run dependency checks and exit without installing |
| `--no-desktop` | Skip the application-menu launcher and icon |
| `--no-autostart` | Skip the login autostart helper and do not start the hidden helper; the `Win+Alt+M` shortcut then works only after you launch Wubby yourself |
| `--help` | Show usage |

## First launch and the automatic Win+Alt+M shortcut

After installing in an X11 session, the hidden background helper is already running (or will start automatically at your next X11 login). Press:

```text
Win+Alt+M        (Super+Alt+M / Meta+Alt+M)
```

- Press once to **show** the HUD. If Spotify has no MPRIS session yet, the HUD starts Spotify and waits for it.
- Press again to **hide** the HUD. The background helper stays running so the shortcut keeps working.
- Wubby registers this X11 global shortcut itself; **no manual desktop keyboard-shortcut setup is required**. No extra Python package or third-party hotkey daemon is used.
- While the HUD is hidden, its refresh/progress/Spotify-window guard timers are paused. While shown, it stays above other windows and on every virtual desktop.
- The autostart entry runs:

  ```text
  wubby --daemon --hidden
  ```

  This starts the helper without showing the HUD. The installer's manual start helper (`wubby --start-helper`) uses the same hidden mode.

You can still launch or toggle Wubby manually:

```bash
~/.local/bin/wubby --toggle
```

Or choose **Wubby** from your application menu. Foreground debugging is also possible:

```bash
~/.local/bin/wubby
```

This starts the HUD in the foreground; press the shortcut or use `--toggle` from another terminal to show/hide it. Logs from a background helper are appended to `~/.cache/wubby.log`.

### If Win+Alt+M is already used by another application

On X11, only one client can grab a key combination. If another app or desktop shortcut already owns `Win+Alt+M`, Wubby logs a line such as:

```text
Wubby: global shortcut Win+Alt+M is unavailable (Win+Alt+M is already grabbed by another application).
```

Wubby keeps working; you can either free `Win+Alt+M` in the other application and restart Wubby, or bind your own fallback shortcut to the full command `~/.local/bin/wubby --toggle` in your desktop's custom keyboard settings:

- **KDE Plasma (tested):** System Settings → Shortcuts → Custom → Edit → New → Global Shortcut → Command or Script.
- **GNOME:** Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts.
- Other desktops have an equivalent custom-shortcut setting.

Using a different manual key avoids the conflict. If you use `--no-autostart`, manual launching or a manual shortcut is the way to start the first instance; the built-in `Win+Alt+M` grab still works once Wubby is running.

## Optional Spotify Web API connection

Without credentials, the HUD controls playback through MPRIS and shows track/artist/album/artwork. To add playlists, Liked Songs, playlist editing and Connect device switching:

1. Follow the illustrated, field-by-field [Spotify Developer setup](spotify-developer-setup.md) to create a personal app, copy its **Client ID** (never the Client Secret), and register `http://127.0.0.1:8888/callback`.
2. Open the HUD, click the top pill and choose **Connect Spotify…**, or run:

   ```bash
   ~/.local/bin/wubby --auth
   ```

3. Paste your **Client ID** (never a Client Secret) and click **Connect**.
4. Complete approval in the browser window that opens. The callback tab shows **Spotify connected**; close it and return to Wubby.

To disconnect and remove the stored tokens:

```bash
~/.local/bin/wubby --disconnect
```

## Configuration and data locations

All paths are created by the application itself when needed, with restrictive permissions. The autostart entry is installed by the installer.

| Path | Purpose | Permissions |
| --- | --- | --- |
| `~/.config/wubby/auth.json` | Optional OAuth Client ID, tokens and profile summary | `0600` file in `0700` directory |
| `~/.config/wubby/state.json` | HUD preferences (recent playlists, visualizer toggle) | `0600` file in `0700` directory |
| `~/.config/autostart/wubby.desktop` | Installer-created login entry that starts the hidden helper for `Win+Alt+M` | `0644` |
| `~/.cache/wubby.sock` | Local control socket for `--toggle`, `--spotify`, `--disconnect` | `0600` |
| `~/.cache/wubby.log` | Output from the background helper when started with `--toggle`/`--start-helper`/autostart; shortcut warnings appear here | User-owned |

Never share `auth.json` or `state.json`; see [Troubleshooting](troubleshooting.md) and [Architecture](architecture.md).

## Updating

This release has no built-in updater. To update from source:

```bash
cd wubby
git pull
./installer/linux/install.sh
```

The installer overwrites the installed script and generated autostart/desktop files. A running helper keeps using the old code until it is restarted (log out and back in, or stop the helper process and launch the HUD again). Your configuration and authorization are preserved. If a hidden helper is already running during the update, the installer leaves it running rather than starting a second instance.

## Uninstall

From the clone of the repository:

```bash
./installer/linux/uninstall.sh
```

This removes the application, desktop entry, icon, login autostart entry (`~/.config/autostart/wubby.desktop`) and runtime cache files (`wubby.sock` and `wubby.log`). Your configuration directory `~/.config/wubby` (preferences and saved Spotify tokens) is **kept** by default.

To remove configuration and tokens as well:

```bash
./installer/linux/uninstall.sh --purge
```

`--purge` asks you to type `yes`; use `--purge --yes` for non-interactive use. The script never kills a running HUD or background helper; if one is still running, log out and back in afterwards. Backup binaries named `wubby.bak.*` are left in place and listed by the uninstaller.
