# Changelog

All notable changes to this project are documented in this file.

## [0.2.0] - 2026-12-31

Project renamed to **Wubby**.

### Changed

- Renamed the project, GitHub repository, local workspace, application source (`src/wubby.py`), icon (`assets/wubby.svg`), installer/uninstaller, desktop entry, runtime identifiers and documentation from the former project name to **Wubby** (`wubby` for technical identifiers and paths).
- User-level paths are now `~/.local/bin/wubby`, `~/.config/wubby/`, `~/.cache/wubby.sock`, `~/.cache/wubby.log`, `~/.local/share/applications/wubby.desktop` and `~/.local/share/icons/hicolor/scalable/apps/wubby.svg`.
- The optional Spotify Developer Client ID environment variable is now `WUBBY_CLIENT_ID`.
- Window title, application name, dialog titles, CLI banner, user-agent strings, temporary cava config prefix and desktop launcher display names now use Wubby.
- Repository and release links now point to <https://github.com/SAINARESH-x/wubby>; the source archive is `wubby-v0.2.0-linux-source.tar.gz` with a matching `.sha256` checksum.

### Preserved

- All application functionality and behavior; only project-name, path, identifier and display-string references were updated.
- MPRIS-only basic mode works without Spotify Developer credentials; optional Web API setup remains OAuth 2.0 Authorization Code + PKCE only, with no Client Secret.
- GPL-3.0-or-later license and third-party notices.
- Linux-only scope: Linux (X11) supported; Windows and macOS are Coming Soon. Source-only release; no binary packages.

### Retired

- The `v0.1.0` release and tag were retired as part of the rename. The original commit remains in Git history.

## [0.1.0] - 2026-12-31

Initial public Linux beta release (superseded by the 0.2.0 rename).

### Added

- Independent public repository packaging for the existing application.
- Beginner-friendly Linux (X11) installer (`installer/linux/install.sh`) with dependency detection, manual package install hints, optional `--check` and `--no-desktop` flags, safe backup of a differing existing binary, and a user-level desktop launcher and icon.
- Linux uninstaller (`installer/linux/uninstall.sh`) that removes the app, launcher, icon and runtime cache files while keeping configuration/tokens by default; `--purge` removes configuration after confirmation.
- Documentation covering installation, optional Spotify Developer setup, troubleshooting, architecture, Linux platform notes and Windows/macOS "Coming Soon" placeholders.
- `LICENSE` (GPL-3.0) and `THIRD_PARTY_NOTICES.md`, selecting GPL-3.0-or-later for compatibility with the PyQt5 application.
- `.gitignore` rules excluding credentials, local state, logs, sockets, caches and build artifacts.

### Preserved

- MPRIS-based playback controls, metadata, album artwork and dynamic album-art theming without Spotify Developer credentials.
- Optional Spotify Web API integration via OAuth 2.0 Authorization Code + PKCE (no Client Secret) for playlists, Liked Songs, playlist editing and Connect devices.
- Lyrics via LRCLIB, optional cava audio visualizer with activity-bar fallback, single-file application architecture and source-only release.

### Known limitations

- Linux (X11) only; tested on KDE Plasma 5.27 (X11) on Linux Mint 22.3. Wayland, other desktop environments, Windows and macOS are unsupported/untested.
- No AppImage, `.deb`, `.rpm`, Flatpak or Snap package is provided.
- Optional Web API features depend on each user's own Spotify Developer app, account type and Spotify's current policies.

[0.2.0]: https://github.com/SAINARESH-x/wubby/releases/tag/v0.2.0
