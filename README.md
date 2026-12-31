<p align="center">
  <img src="assets/wubby.svg" width="112" alt="Wubby icon">
</p>

<h1 align="center">Wubby</h1>

<p align="center">
  A smoked-glass, always-on-top Spotify controller for Linux desktops.<br>
  <strong>Linux beta v0.2.0</strong> &nbsp;·&nbsp; Windows: <strong>Coming Soon</strong> &nbsp;·&nbsp; macOS: <strong>Coming Soon</strong>
</p>

> **Independent community project.** Wubby is not affiliated with, endorsed by, or sponsored by Spotify AB. Spotify is a trademark of Spotify AB.

Wubby puts Spotify playback into a compact, frameless glass panel that sits above your windows and tints itself from the current album artwork. Playback controls, track details and artwork come from **MPRIS** through `playerctl`, so the HUD works **without any Spotify Developer account or credentials**. If you want playlist browsing, Liked Songs and Connect device switching, you can optionally connect your own free Spotify Developer app using OAuth 2.0 with PKCE.

---

## Platform availability

| Platform | Status |
| --- | --- |
| **Linux** (X11) | **Beta** — source installation via the included script |
| **Windows** | **Coming Soon** — development has not started |
| **macOS** | **Coming Soon** — development has not started |

Linux is the only supported platform in this release. See [`platforms/linux/README.md`](platforms/linux/README.md), [`platforms/windows/README.md`](platforms/windows/README.md) and [`platforms/macos/README.md`](platforms/macos/README.md).

---

## Screenshots

<p align="center">
  <img src="assets/screenshots/wubby-desktop.png" width="1000" alt="Wubby compact HUD showing the currently playing track, album artwork, playback source, controls and visualizer on a Linux desktop">
</p>

*Wubby's compact HUD showing a connected Spotify session on Linux (X11), with album-art theming, playback source, controls, seek bar, volume and visualizer.*

---

## Features

### Works out of the box with MPRIS (no Spotify credentials needed)

- **Playback controls** — play/pause, previous/next, seek, volume/mute, shuffle and repeat.
- **Now playing** — track title, artist, album and album artwork.
- **Album-art theming** — the glass panel and accent colours are extracted from the artwork, with a neutral fallback.
- **Lyrics** — synced or plain lyrics from [LRCLIB](https://lrclib.net) when you open the lyrics view (requires internet; no account or API key).
- **Visualizer** — activity bars by default, or audio-reactive bars through optional `cava`.
- **Compact HUD workflow** — keeps the native Spotify window minimised while you use the HUD; the Spotify button brings it back. Assign a global shortcut in your desktop settings to toggle the HUD.
- **Expandable panel** — track and album details, quick actions, and visualizer/lyrics settings.

### Optional Spotify Web API features (your own free Developer app)

- **Real playlist browser** — browse and switch between your Spotify playlists and Liked Songs, with type-to-search.
- **Truthful playback source** — shows which playlist or Liked Songs is playing.
- **Liked Songs** — like or remove the current track.
- **Playlist editing** — add the current track to an existing playlist or create a new private playlist.
- **Spotify Connect** — list available devices and transfer playback (availability depends on your account and Spotify's current policies).
- **Secure OAuth** — Authorization Code flow with PKCE (`S256`), state validation, a loopback-only redirect listener, and local token storage with owner-only permissions. **No Client Secret is used or requested.**

Some Web API actions can require Spotify Premium or features that Spotify makes available only to eligible accounts/apps. Basic HUD functionality never depends on them.

---

## Linux installation

### Requirements

- A Linux desktop running an **X11 session**. This release is tested on **KDE Plasma 5.27 (X11)** on Linux Mint 22.3; other X11 desktops are untested.
- **Python 3.8+** with **PyQt5 5.15+**.
- **Spotify desktop client for Linux**, installed so the `spotify` command is on your `PATH` and MPRIS is available.
- Required command-line tools: **`playerctl`**, **`wmctrl`**, **`xdotool`**, **`xprop`**, **`pgrep`**.
- Optional: **`cava`** for the audio-reactive visualizer, the **Ubuntu Sans** font for the intended typography (falls back to your default font), and an internet connection for lyrics/artwork.

On Debian, Ubuntu or Linux Mint, install the required packages with:

```bash
sudo apt install python3 python3-pyqt5 playerctl wmctrl xdotool x11-utils procps
```

Package names for Fedora and Arch, plus full details, are in [`docs/installation.md`](docs/installation.md). The installer **never** runs `sudo` or installs packages for you.

### Install

```bash
git clone https://github.com/SAINARESH-x/wubby.git
cd wubby
./installer/linux/install.sh
```

The installer checks dependencies, installs the application to `~/.local/bin/wubby`, and adds a **Wubby** launcher and icon to your application menu. An existing differing binary is backed up first as `wubby.bak.<timestamp>`.

### Launch and configure

```bash
~/.local/bin/wubby --toggle
```

Or choose **Wubby** from your application menu. The first launch starts the background helper, starts Spotify if no MPRIS session is present, and shows the HUD.

**Global shortcut (manual):** the application does not register a system-wide hotkey by itself. In your desktop's custom keyboard shortcuts, assign:

```text
~/.local/bin/wubby --toggle
```

For example, on KDE Plasma: *System Settings → Shortcuts → Custom → Edit → New → Global Shortcut → Command or Script*.

### Uninstall

From the repository folder:

```bash
./installer/linux/uninstall.sh
```

This removes the application, launcher, icon and runtime cache files, while **keeping** your configuration and saved Spotify tokens in `~/.config/wubby`. To remove those too, run `./installer/linux/uninstall.sh --purge` (it asks for confirmation first).

---

## Optional Spotify Developer setup

You do **not** need a Spotify Developer account for the HUD to work. Connecting one unlocks playlists, Liked Songs, playlist editing and Connect device switching.

1. Open the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) and create a personal app.
2. Copy its **Client ID** (never its Client Secret — this app never uses one).
3. Add this exact **Redirect URI** in the app settings: `http://127.0.0.1:8888/callback`.
4. In the HUD, open the top pill and choose **Connect Spotify…**, or run `~/.local/bin/wubby --auth`.
5. Enter your Client ID and approve access in your browser.

Each user is responsible for their own Spotify Developer application and for complying with Spotify's applicable developer terms and policies. This project does not describe this setup as a workaround for Spotify's restrictions and does not guarantee eligibility for unrestricted public access. See the step-by-step guide: [`docs/spotify-developer-setup.md`](docs/spotify-developer-setup.md).

---

## Usage and keyboard shortcuts

### Keyboard shortcuts (HUD focused)

| Shortcut | Action |
| --- | --- |
| `Space` | Play / pause |
| `Shift+N` | Next track |
| `Shift+P` | Previous track |
| `Shift+S` | Toggle shuffle |
| Type text | Search playlists while the source menu is open |
| `↑` / `↓` / `PageUp` / `PageDown` | Move through menu rows |
| `Enter` | Activate the selected menu row |
| `Esc` | Clear search, then close the open menu |
| `Ctrl+V` | Paste into the menu search |

### Interface

| Control | Action |
| --- | --- |
| Top pill | Open the source menu: playlists and Liked Songs when connected, or **Connect Spotify…** when not |
| Album art / track info | Now-playing display; right-click the track info to open Track Actions |
| Heart button | Like or unlike the current track (requires Spotify connection) |
| More (`…`) button | Track Actions: save to Liked Songs, add to a new or existing playlist |
| Device button | Spotify Connect devices and **Open Spotify app** |
| Lyrics button | Show lyrics from LRCLIB for the current track |
| Expand button | Track/album details, quick actions and visualizer/lyrics settings |
| Spotify button | Reveal or start the native Spotify window |
| Seek bar | Click or drag to seek |
| Volume slider / speaker button | Adjust volume / mute |
| Shuffle / Repeat buttons | Toggle shuffle; cycle repeat Off → Playlist → Track |

### Command-line options

| Command | Purpose |
| --- | --- |
| `wubby --toggle` | Toggle the HUD; starts the background helper if it is not running |
| `wubby --spotify` | Reveal the native Spotify window, or start Spotify |
| `wubby --auth` | Run the optional Spotify Web API authorization flow in a terminal |
| `wubby --disconnect` | Remove saved Spotify tokens (and notify a running HUD) |

Running `wubby` with no arguments also starts the HUD in the foreground (useful for debugging).

---

## Dependencies and compatibility

| Component | Required? | Notes |
| --- | --- | --- |
| Linux with X11 | Required | Uses `wmctrl`, `xdotool` and `xprop`; Wayland is not supported or tested |
| Python 3.8+ | Required | Developed and tested with Python 3.12.3 |
| PyQt5 5.15+ | Required | Tested with PyQt5 5.15.10 / Qt 5.15.13 |
| Spotify desktop client | Required | Must provide `spotify` and MPRIS |
| `playerctl` | Required | MPRIS metadata and playback control |
| `wmctrl`, `xdotool`, `xprop` | Required | X11 window management helpers |
| `pgrep` (procps) | Required | Process detection |
| `cava` | Optional | Audio-reactive visualizer; activity bars are used when unavailable |
| Ubuntu Sans font | Optional | Falls back to the system default font |
| Spotify Developer Client ID | Optional | Only for playlists, Liked Songs, playlist editing and Connect devices |

**Tested environment for v0.2.0:** Linux Mint 22.3, KDE Plasma 5.27.12 on X11, Python 3.12.3, PyQt5 5.15.10 (Qt 5.15.13), playerctl 2.4.1, wmctrl 1.07, xdotool 3.20160805.1, xprop 1.2.6, procps 4.0.4, cava 0.7.4, Ubuntu Sans installed.

**Not provided in v0.2.0:** no AppImage, `.deb`, `.rpm`, Flatpak or Snap package is built or claimed. Linux installation is from source using the included script. Windows and macOS are not implemented.

---

## Troubleshooting

Quick checks:

```bash
# Are the tools installed?
command -v spotify playerctl wmctrl xdotool xprop pgrep python3

# Is Spotify exposing MPRIS?
playerctl -p spotify status

# Does PyQt5 import?
python3 -c "import PyQt5.QtCore; print('PyQt5 OK')"

# Re-run the dependency check
./installer/linux/install.sh --check
```

Common causes: a Wayland session, missing X11 helpers, Spotify not running yet, `~/.local/bin` not on `PATH`, port `8888` already in use during Spotify authorization, or a Redirect URI that does not exactly match `http://127.0.0.1:8888/callback`. See [`docs/troubleshooting.md`](docs/troubleshooting.md) for detailed fixes.

Runtime log: `~/.cache/wubby.log`.

---

## Privacy and security

- **No telemetry or analytics.** The project does not include crash reporting, tracking or update pings.
- **Basic mode is local.** With no Spotify credentials, playback data comes from Spotify's MPRIS interface via `playerctl`. Album artwork is loaded from the URL (or local file) Spotify reports through MPRIS. Lyrics are requested from `https://lrclib.net` only when you open lyrics.
- **Optional Web API access uses PKCE.** The app uses OAuth 2.0 Authorization Code + PKCE (`S256`) with a loopback-only listener on `127.0.0.1:8888/callback` and validates the OAuth `state`. No Client Secret is used, requested or stored.
- **Credentials stay local.** Your Client ID, access token, refresh token and profile summary are stored in `~/.config/wubby/auth.json` with mode `0600` inside a `0700` directory. HUD preferences are in `state.json` with mode `0600`. The local control socket `~/.cache/wubby.sock` is also `0600`.
- **Never share `auth.json`.** Treat tokens and your personal Client ID as private. Do not paste them into issues, screenshots or chat. Use `~/.local/bin/wubby --disconnect` to remove stored tokens.
- **No Spotify branding or secrets are bundled.** The Wubby icon is an original project asset; the README screenshot is an authentic capture that incidentally includes third-party album artwork and browser interface elements (see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)). No Client ID, token or personal configuration is included.

More detail: [`docs/architecture.md`](docs/architecture.md) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

## Contributing

Bug reports, documentation improvements and focused pull requests are welcome. Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) first, and never include tokens, credentials, personal configuration or screenshots containing them.

---

## License and disclaimer

This project is licensed under the **GNU General Public License v3.0 or later** (`GPL-3.0-or-later`). See [`LICENSE`](LICENSE) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

This is an **independent community project**. It is **not affiliated with, endorsed by, or sponsored by Spotify AB**. "Spotify" is a trademark of Spotify AB and is used only to describe interoperability. The software is provided "as is", without warranty of any kind; see the license for details. Use of Spotify's services is governed by Spotify's own terms and policies.
