# Changelog

All notable changes to this project are documented in this file.

## [0.3.0] - 2027-01-02

Built-in global shortcut and automatic background helper.

### Added

- Built-in **Win+Alt+M** (`Super+Alt+M` / `Meta+Alt+M`) X11 global shortcut that shows and hides the Wubby HUD. It is registered directly through the system `libX11` library using Python's standard-library `ctypes`; no new Python package, `xlib` dependency or third-party hotkey daemon is required.
- Hidden background-helper mode (`wubby --daemon --hidden`) and `wubby --start-helper`, which starts the hidden helper if it is not already running and waits for its local socket to become ready.
- Login autostart entry (`~/.config/autostart/wubby.desktop`) installed by default, running `wubby --daemon --hidden` so `Win+Alt+M` works after login without showing the HUD first.
- Immediate hidden-helper launch during installation when an X11 session is detected, so `Win+Alt+M` works right away without logging out.
- New installer option `--no-autostart` to skip the login autostart entry and immediate hidden helper start.
- Uninstaller now removes the login autostart entry along with the other installed files.
- Detailed, field-by-field Spotify Developer app setup guide with six original illustrative guide mockups (`assets/guides/spotify-01-dashboard.png` through `spotify-06-authorize.png`), covering opening the dashboard, creating an app, every form field, copying the Client ID, verifying the Redirect URI, connecting in Wubby and approving access. The images are clearly labelled as generated mockups, not genuine Spotify UI screenshots.
- README now includes the desktop screenshot, a visual setup checklist with generated illustrations, built-in shortcut instructions, autostart behavior, CLI reference and `libX11` dependency notes.

### Changed

- Source release archive: `wubby-v0.3.0-linux-source.tar.gz` with a matching `.sha256` checksum, including the README screenshot and generated Spotify setup guide images.
- README and documentation frame the HUD around shortcut toggling: it stays above other windows **while visible**, while `Win+Alt+M` shows/hides it.
- Wubby polls MPRIS and guards native Spotify windows only while the HUD is visible. A hidden background helper idles without starting Spotify, polling metadata or minimising the user's Spotify window until the shortcut is pressed.
- `wubby --toggle` starts the normal visible HUD when no helper is running; with a running hidden helper it toggles the HUD through the local control socket.
- Installer dependency checks now explicitly verify that `libX11` can be loaded; package hints and documentation mention it.
- Updated installation, troubleshooting, architecture, Linux platform notes, contributing guidance and third-party notices for the new shortcut, helper, autostart and guide visuals.
- Version bumped to 0.3.0.

### Preserved

- MPRIS-only basic mode works without Spotify Developer credentials; optional Web API access remains OAuth 2.0 Authorization Code + PKCE only, with no Client Secret requested, used or stored.
- GPL-3.0-or-later license and third-party notices.
- Linux (X11) only beta scope; source-only release with no binary packages. Windows and macOS remain Coming Soon.
- User-level installer/uninstaller behavior: never uses `sudo`, never installs packages, and keeps configuration/tokens on default uninstall.

### Known limitations

- The built-in shortcut is fixed to `Win+Alt+M` in this release; if another X11 client already owns that combination, Wubby logs a warning and a manual desktop shortcut to `wubby --toggle` can be used as a fallback.
- Built-in shortcut toggling and the hidden autostart helper were verified under a nested X11 server (Xephyr) and in isolated installer tests, not in a live desktop login session. Other X11 desktop environments and Wayland remain unsupported or untested.
- A running helper is not terminated by the uninstaller or restarted by an update; log out and back in (or stop it manually) to unload it.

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

[0.3.0]: https://github.com/SAINARESH-x/wubby/releases/tag/v0.3.0
[0.2.0]: https://github.com/SAINARESH-x/wubby/releases/tag/v0.2.0
