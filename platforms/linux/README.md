# Linux

**Status: Beta (v0.3.0) — supported release platform.**

Wubby runs on Linux desktops using **X11**. It is tested on Linux Mint 22.3 with KDE Plasma 5.27.12 on X11 (Python 3.12.3, PyQt5 5.15.10 / Qt 5.15.13). Other X11 desktops and distributions are untested.

## Requirements

- X11 session and the system `libX11` library (Wayland is not supported or tested)
- Python 3.8+ and PyQt5 5.15+
- Spotify desktop client for Linux, providing the `spotify` command and MPRIS
- `playerctl`, `wmctrl`, `xdotool`, `xprop`, `pgrep`
- Optional: `cava` (audio-reactive visualizer), Ubuntu Sans font, internet (lyrics, artwork, optional Web API)

## Install

```bash
git clone https://github.com/SAINARESH-x/wubby.git
cd wubby
./installer/linux/install.sh
```

The installer checks dependencies, installs to `~/.local/bin/wubby`, adds a desktop launcher, installs the login autostart helper (`~/.config/autostart/wubby.desktop`) and—in a current X11 session—starts that helper hidden immediately. It does not install packages or use `sudo`.

## Toggle with Win+Alt+M

After installation, press **`Win+Alt+M`** (`Super+Alt+M`) to show Wubby and press it again to hide it. Wubby registers this X11 global shortcut automatically while its background helper or foreground app is running; no manual desktop shortcut is required. The helper starts hidden and idles until the first press, then shows the HUD.

```bash
~/.local/bin/wubby --toggle       # manual toggle
~/.local/bin/wubby --start-helper # start hidden helper if needed
```

If another application already owns `Win+Alt+M`, Wubby logs a warning in `~/.cache/wubby.log` and you can bind `~/.local/bin/wubby --toggle` manually in your desktop's custom shortcut settings. See [Installation](../../docs/installation.md#first-launch-and-the-automatic-winaltm-shortcut) and [Troubleshooting](../../docs/troubleshooting.md#winaltm-does-nothing).

Use `./installer/linux/install.sh --no-autostart` to skip the login autostart helper and the immediate hidden start.

## Uninstall

```bash
./installer/linux/uninstall.sh
```

The uninstaller removes the application, desktop launcher, icon, autostart helper and runtime cache files. Configuration and tokens in `~/.config/wubby` are kept unless you add `--purge`.

## Documentation

- [Installation](../../docs/installation.md)
- [Optional Spotify Developer setup (illustrated)](../../docs/spotify-developer-setup.md)
- [Troubleshooting](../../docs/troubleshooting.md)
- [Architecture](../../docs/architecture.md)

No Linux binary packages (AppImage, `.deb`, `.rpm`, Flatpak, Snap) are built or claimed in v0.3.0; installation is from source with the included script.
