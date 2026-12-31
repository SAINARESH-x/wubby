# Linux

**Status: Beta (v0.1.0) — supported release platform.**

Spotify Cyber HUD runs on Linux desktops using **X11**. It is tested on Linux Mint 22.3 with KDE Plasma 5.27.12 on X11 (Python 3.12.3, PyQt5 5.15.10 / Qt 5.15.13). Other X11 desktops and distributions are untested.

## Requirements

- X11 session (Wayland is not supported or tested)
- Python 3.8+ and PyQt5 5.15+
- Spotify desktop client for Linux, providing the `spotify` command and MPRIS
- `playerctl`, `wmctrl`, `xdotool`, `xprop`, `pgrep`
- Optional: `cava` (audio-reactive visualizer), Ubuntu Sans font, internet (lyrics, artwork, optional Web API)

## Install

```bash
git clone https://github.com/SAINARESH-x/spotify-cyber-hud.git
cd spotify-cyber-hud
./installer/linux/install.sh
```

The installer checks dependencies, installs to `~/.local/bin/spotify-cyber-hud` and adds a desktop launcher. It does not install packages or use `sudo`.

## Launch

```bash
~/.local/bin/spotify-cyber-hud --toggle
```

Assign your desktop's custom global shortcut to the same command. The HUD does not register a system-wide hotkey by itself.

## Uninstall

```bash
./installer/linux/uninstall.sh
```

Configuration and tokens in `~/.config/spotify-cyber-hud` are kept unless you add `--purge`.

## Documentation

- [Installation](../../docs/installation.md)
- [Optional Spotify Developer setup](../../docs/spotify-developer-setup.md)
- [Troubleshooting](../../docs/troubleshooting.md)
- [Architecture](../../docs/architecture.md)

No Linux binary packages (AppImage, `.deb`, `.rpm`, Flatpak, Snap) are built or claimed in v0.1.0; installation is from source with the included script.
