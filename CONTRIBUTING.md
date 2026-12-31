# Contributing to Spotify Cyber HUD

Thanks for your interest in improving Spotify Cyber HUD! This is an independent community project for Linux (X11). Windows and macOS are "Coming Soon" and development for them has not started; please keep issues and pull requests focused on the supported Linux release unless a maintainer has agreed otherwise.

## Reporting bugs

Please open a GitHub issue with:

- Your distribution, desktop environment, and whether the session is **X11 or Wayland** (Wayland is currently unsupported; reports are still useful for tracking).
- The release version (for example v0.1.0).
- Clear steps to reproduce and the exact error message.
- Relevant terminal output or log lines with personal information removed.

**Never include any of the following in issues, pull requests, screenshots or commits:**

- `~/.config/spotify-cyber-hud/auth.json`
- OAuth access or refresh tokens
- Your Spotify Client ID or Client Secret
- `state.json` or personal listening/playlist data
- Screenshots showing account names, private playlist names or credentials

If you are reporting a security vulnerability, do not publish secrets or exploit details involving real accounts; open a minimal issue asking for a private channel if one is available on the repository.

## Development setup

1. Install the runtime dependencies listed in [docs/installation.md](docs/installation.md). On Debian/Ubuntu/Mint:

   ```bash
   sudo apt install python3 python3-pyqt5 playerctl wmctrl xdotool x11-utils procps
   ```

2. Clone your fork and create a branch:

   ```bash
   git clone https://github.com/<your-fork>/spotify-cyber-hud.git
   cd spotify-cyber-hud
   git switch -c fix/short-description
   ```

3. The application is a single Python file, `src/spotify-cyber-hud.py`. You can run it directly:

   ```bash
   python3 src/spotify-cyber-hud.py
   ```

   The app reads and writes `~/.config/spotify-cyber-hud/` and uses `~/.cache/spotify-cyber-hud.sock` / `.log`. If you already use the HUD daily, test changes with a separate user account or an isolated `HOME` so you do not disturb your working setup or credentials. The app still talks to the real desktop session's MPRIS/X11, so avoid destructive experiments.

4. Validate syntax and imports before opening a pull request:

   ```bash
   python3 -c "compile(open('src/spotify-cyber-hud.py', encoding='utf-8').read(), 'spotify-cyber-hud.py', 'exec'); print('syntax OK')"
   python3 -c "import PyQt5.QtCore, PyQt5.QtGui, PyQt5.QtNetwork, PyQt5.QtWidgets; print('imports OK')"
   bash -n installer/linux/install.sh
   bash -n installer/linux/uninstall.sh
   ```

5. When changing scripts or packaging, test the installer and uninstaller against a temporary `HOME` (never against real credentials) and check that the installed file matches `src/spotify-cyber-hud.py`.

## Guidelines

- **Preserve basic MPRIS functionality without credentials.** Never make a Spotify Developer Client ID or OAuth connection mandatory for playback controls, metadata, artwork or the core HUD.
- **Preserve OAuth security.** Keep Authorization Code + PKCE (`S256`), state validation, loopback-only callback handling, and owner-only file permissions (`0700` directory, `0600` files). Never add a Client Secret, bundled Client ID, hardcoded token or credential logging.
- **Keep Linux/X11 honesty.** Do not claim Wayland, Windows, macOS, desktop-environment or package compatibility that has not been implemented and tested. Do not add unverified build/package claims.
- **No Spotify branding or assets** that imply official affiliation. The project is independent and community-run.
- **Stay respectful of Spotify's terms.** Do not add features that bypass Spotify restrictions, scrape private data or misrepresent API results.
- **Keep the packaging simple.** The application is intentionally a single file; avoid unnecessary abstractions or new mandatory dependencies. Optional tools (such as `cava`) must degrade gracefully.
- **No personal paths, credentials, tokens, Client IDs, logs, screenshots with personal data, or local configuration** in commits.
- Update documentation and `CHANGELOG.md` for user-visible changes.
- Match the existing code style (4-space indentation, descriptive names, clear error messages) and keep diffs focused.

## Pull requests

- Describe what changed and why, and how you tested it (include your distro/desktop/session).
- Confirm that no credentials, tokens or personal data are included.
- By contributing, you agree that your contributions are licensed under the project's license, **GPL-3.0-or-later**.
- Be kind and constructive in reviews and discussions.
