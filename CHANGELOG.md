# Changelog

All notable changes to this project are documented in this file.

## [0.1.0] - 2026-12-31

First public Linux beta release.

### Added

- Independent public repository packaging for the existing Spotify Cyber HUD application.
- Beginner-friendly Linux (X11) installer (`installer/linux/install.sh`) with:
  - Python, PyQt5, command and Spotify client dependency detection;
  - clear missing-dependency messages and manual package install hints (the installer never installs packages or uses `sudo`);
  - Wayland and missing-graphical-session warnings;
  - optional `--check` and `--no-desktop` flags;
  - safe backup of a different existing `~/.local/bin/spotify-cyber-hud` before replacing it;
  - user-level desktop launcher (`spotify-cyber-hud.desktop`) and original icon integration.
- Linux uninstaller (`installer/linux/uninstall.sh`) that removes the app, launcher, icon and runtime cache files while keeping configuration/tokens by default; `--purge` removes configuration after confirmation.
- Original project icon (`assets/icon.svg`).
- Documentation:
  - `README.md` with features, installation, usage, shortcuts, privacy notes, disclaimer and Windows/macOS Coming Soon status;
  - `docs/installation.md`, `docs/spotify-developer-setup.md`, `docs/troubleshooting.md`, `docs/architecture.md`;
  - Linux platform notes and Windows/macOS "Coming Soon" placeholders.
- `LICENSE` (GPL-3.0) and `THIRD_PARTY_NOTICES.md`, selecting GPL-3.0-or-later for compatibility with the PyQt5 application.
- `.gitignore` rules excluding credentials, local state, logs, sockets, caches and build artifacts.

### Preserved

- Application source (`src/spotify-cyber-hud.py`) is byte-for-byte identical to the verified working build (SHA-256 `97296127fa7af043239c7b7d8c653b3737907c641dc194591fa2b6e73e7bd9e9`).
- MPRIS-based playback controls, metadata, album artwork and dynamic album-art theming without Spotify Developer credentials.
- Optional Spotify Web API integration via OAuth 2.0 Authorization Code + PKCE (no Client Secret) for playlists, Liked Songs, playlist editing and Connect devices.
- Lyrics via LRCLIB, optional cava audio visualizer with activity-bar fallback, original configuration paths and single-file architecture.

### Known limitations

- Linux (X11) only; tested on KDE Plasma 5.27 (X11) on Linux Mint 22.3. Wayland, other desktop environments, Windows and macOS are unsupported/untested.
- No AppImage, `.deb`, `.rpm`, Flatpak or Snap package is provided.
- Optional Web API features depend on each user's own Spotify Developer app, account type and Spotify's current policies.

[0.1.0]: https://github.com/SAINARESH-x/spotify-cyber-hud/releases/tag/v0.1.0
