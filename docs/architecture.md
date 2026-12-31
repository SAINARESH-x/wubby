# Architecture

Spotify Cyber HUD is a single-file PyQt5 desktop application (`src/spotify-cyber-hud.py`, about 8,300 lines) plus a thin Linux packaging layer (installer, uninstaller, documentation and assets). The application source in this repository is byte-for-byte identical to the verified working build (SHA-256 `97296127fa7af043239c7b7d8c653b3737907c641dc194591fa2b6e73e7bd9e9`). Packaging did not rewrite or restructure the program.

## High-level view

```text
                         ┌──────────────────────────────┐
                         │   Spotify desktop client     │
                         │   (proprietary, separate)    │
                         └───────────┬──────────────────┘
                                     │ MPRIS over D-Bus
                                     ▼
┌──────────────┐   subprocess   ┌──────────┐   metadata/actions   ┌─────────────────────┐
│ playerctl    │◄──────────────►│          │◄────────────────────►│                     │
└──────────────┘                │          │                      │  Spotify Cyber HUD  │
┌──────────────┐   subprocess   │          │                      │  (PyQt5 / Qt 5)     │
│ wmctrl,      │◄──────────────►│          │                      │                     │
│ xdotool,     │  X11 window    │          │                      │  - HUD widget       │
│ xprop, pgrep │  management    │          │                      │  - Auth / API       │
└──────────────┘                │          │                      │  - Lyrics           │
┌──────────────┐   QProcess     │          │                      │  - CavaFeed         │
│ cava         │◄──────────────►│          │                      │  - Controller       │
└──────────────┘  (optional)    └──────────┘                      └───┬───────┬─────────┘
                                                                      │       │
                  ┌───────────────────────────────────────────────────┘       │
                  │ HTTPS / QtNetwork                                         │ HTTPS (optional)
                  ▼                                                           ▼
        ┌──────────────────────┐                         ┌──────────────────────────────────┐
        │ Album art URL (MPRIS)│                         │ Spotify Web API                  │
        │ LRCLIB lyrics API    │                         │ OAuth: accounts.spotify.com      │
        └──────────────────────┘                         │ loopback callback 127.0.0.1:8888 │
                                                         └──────────────────────────────────┘

┌──────────────────────────────┐   AF_UNIX SOCK_DGRAM   ┌──────────────────────────────────┐
│ CLI: --toggle / --spotify /  │───────────────────────►│ Running HUD daemon (--daemon)    │
│ --disconnect                 │  ~/.cache/spotify-     │ toggles HUD, opens Spotify,      │
└──────────────────────────────┘  cyber-hud.sock        │ disconnects account              │
                                                         └──────────────────────────────────┘
```

## Source layout inside `src/spotify-cyber-hud.py`

| Area (approximate lines) | Responsibility |
| --- | --- |
| Constants and paths | `CONFIG_DIR`, `AUTH_FILE`, `STATE_FILE`, `SOCKET`, OAuth endpoints, scopes, `REDIRECT_PORT=8888`, `REDIRECT_PATH=/callback`, `CLIENT_ID_ENV`, UI geometry, fonts |
| Process / window helpers | `run`, `mpris_ready`, `spotify_running`, `spotify_windows`, `hide_spotify`, `show_spotify` |
| Spotify Web API client | `SpotifyAuth` (local token store/refresh), `OAuthCallbackServer`, `spotify_pkce_login`, `SpotifyClient` (playlists, playback, library, playlists edits, devices) |
| Lyrics | `parse_lrc`, `fetch_lyrics` against LRCLIB (plain and synced LRC) |
| Rendering helpers | Panel paths, shadows, album-art palette extraction, blurred artwork, dynamic glass background, icon painting |
| Custom widgets | `AlbumArt`, `IconButton`, `VolumeSlider`, `SeekBar`, `SourcePill`, `SourceMenu`, `Visualizer`, `GlassAction`, `QuickMenu`, `DeviceMenu`, `TextInputDialog`, `AuthDialog` |
| Background feeds | `CavaFeed` (`QProcess` running `cava` with a temporary config; emits 0..1 bands), `Worker` / `spawn_worker` for network tasks |
| `HUD` | Main frameless window: UI composition, painting, timers, state, menus, overlays, actions, optional API calls, lyrics, artwork, window rules |
| `Controller` and `main` | Unix datagram socket controller, CLI handling (`--toggle`, `--spotify`, `--auth`, `--disconnect`) |

## Runtime data flow

### 1. MPRIS playback (always available)

- A 1-second `QTimer` calls `HUD.refresh()`, which runs:

  ```text
  playerctl -p spotify metadata --format "{{status}}|||{{title}}|||{{artist}}|||{{album}}|||{{mpris:artUrl}}|||{{position}}|||{{mpris:length}}|||{{shuffle}}|||{{loop}}|||{{volume}}|||{{mpris:trackid}}|||{{xesam:url}}"
  ```

- The parsed fields drive the title/artist/album labels, progress bar interpolation (100 ms timer), shuffle/repeat/volume states, track identity and artwork URL.
- Control buttons invoke `playerctl -p spotify play-pause | next | previous | position <sec> | volume <0..1> | shuffle On|Off | loop None|Playlist|Track`.
- If `playerctl` reports no Spotify player, `ensure_spotify()` starts `spotify` if the process is absent and polls for an MPRIS session for roughly 30 seconds via `start_timer`, showing connection status in the HUD.

### 2. Album artwork and theming

- `mpris:artUrl` is loaded either from a local `file://` path or over the network with `QNetworkAccessManager`.
- `extract_palette()` derives accent colours from the artwork; `blur_artwork()` creates a blurred backdrop; the glass panel cross-fades to the new palette over 0.65 s. Missing or failed artwork falls back to a neutral palette.
- Artwork URLs are cached in memory (bounded to 20 entries).

### 3. Lyrics

- Opening the lyrics view or expanded panel starts `fetch_lyrics(title, artist, album, duration)` on a worker thread.
- Requests go to `https://lrclib.net` with a user agent and JSON accept header. Results are cached in memory (16 entries) and include synced LRC or plain text, or an honest "not found / instrumental / unavailable" status.
- Nothing is fetched unless the lyrics view is enabled for a music track.

### 4. Audio visualizer

- `CavaFeed` writes a temporary cava configuration and launches `cava -p <config>` with raw ASCII output on stdout.
- If `cava` is not installed or produces no data within 2.5 s, the feed reports unavailable and the visualizer draws deterministic activity bars instead. The temporary config is removed on stop.
- The visualizer toggle is persisted in `state.json`.

### 5. Optional Spotify Web API

- **Authorization:** `spotify_pkce_login()` creates an `OAuthCallbackServer` bound to `127.0.0.1:8888` (falling back to an ephemeral loopback port if busy), builds an authorization URL with scopes, `state`, and PKCE `code_challenge` (`S256`), opens the browser, waits for the callback, validates `state`, and exchanges the code + verifier at `https://accounts.spotify.com/api/token` without a Client Secret. The browser opening and HTTP wait run off the Qt UI thread (`AuthBridge` / worker threads).
- **Token storage:** `SpotifyAuth` persists `client_id`, `access_token`, `refresh_token`, `expires_at`, `scope`, a small `user` summary and `liked_playlist_id` to `auth.json` using a temp file + `os.replace`, mode `0600`, in a `0700` config directory. Expired access tokens are refreshed automatically; HTTP 401 triggers one refresh retry.
- **Requests:** `SpotifyClient.api()` calls `https://api.spotify.com/v1` with `Authorization: Bearer <token>` via `urllib.request` on worker threads. Errors are translated into concise messages (403 permissions/Premium, 404, 429 rate limit with capped retry-after wait, 401 re-auth hint).
- **Features:** playlist list (paginated, up to 400 items), current playback context, playlist-name lookup, library like state/add/remove, create playlist, add track to playlist, device list and playback transfer. The code comments note that it uses the Web API routes current at the time of development (`/me/library`, `/me/library/contains`, `/me/playlists`, `/playlists/{id}/items`).

### 6. Local control socket and CLI

- The GUI process binds an `AF_UNIX` `SOCK_DGRAM` socket at `~/.cache/spotify-cyber-hud.sock` (mode `0600`), removing a stale socket first. A `QSocketNotifier` handles commands:
  - `toggle` — show/hide the HUD
  - `spotify` — reveal/start native Spotify
  - `disconnect` — clear stored tokens and reset Web API state
- CLI entry points:
  - `--toggle` sends `toggle` if the socket accepts it; otherwise it opens the log file and spawns `python3 <script> --daemon` detached, which runs the normal GUI.
  - `--spotify` sends `spotify` or falls back to `show_spotify()`.
  - `--disconnect` sends `disconnect` or clears `auth.json` directly.
  - `--auth` runs a terminal OAuth flow (`cli_auth`).
  - No arguments starts the GUI in the foreground.

### 7. X11 window integration

- The HUD uses `Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint`, translucent background and a fixed size (836×382 compact, taller when lyrics/expanded).
- A 350 ms guard timer minimises native Spotify windows (`wmctrl`, `xdotool`, `xprop`) while the HUD is the active surface, adding `skip_taskbar,skip_pager`. The Spotify button sets `_native_exposed = True`, hides the HUD and restores/shows the native window. This behaviour is X11-specific and tested on KDE Plasma X11.
- `apply_window_rules()` adds the "above" state with `wmctrl` and moves the HUD to all desktops using `xdotool set_desktop_for_window <winId> -1`.
- The HUD itself does not register a global hotkey; the desktop environment runs `--toggle`.

## Storage and permissions

| Path | Written by | Contents | Protection |
| --- | --- | --- | --- |
| `~/.config/spotify-cyber-hud/auth.json` | `SpotifyAuth.save()` | Client ID, OAuth tokens, expiry, scopes, profile summary, Liked Songs playlist ID | Directory created `0700`; temp file opened `0600`, chmod `0600`, atomic `os.replace` |
| `~/.config/spotify-cyber-hud/state.json` | `HUD._save_playlist_state()` | Recent playlist keys, last playback context key, visualizer enabled | Same safe pattern: `0700` dir, `0600` temp + replace |
| `~/.cache/spotify-cyber-hud.sock` | `Controller` | Local control socket | `chmod 0600` |
| `~/.cache/spotify-cyber-hud.log` | CLI `--toggle` launch | stdout/stderr of background helper | User's default umask |
| `/tmp/spotify-hud-cava-*.conf` (transient) | `CavaFeed` | Temporary cava config (no user secrets) | Removed when cava stops |

The app does not create configuration directories at import time; it creates them lazily when saving auth or state, using `mkdir(parents=True, exist_ok=True)` and restrictive modes.

## Dependencies and licensing

- **Runtime code:** Python 3 standard library only, plus **PyQt5** (QtCore, QtGui, QtNetwork, QtWidgets).
- **External processes:** `playerctl`, `wmctrl`, `xdotool`, `xprop`, `pgrep`, `spotify`, optional `cava`.
- **Services:** Spotify Web API / Accounts (optional), LRCLIB (optional lyrics), album artwork URLs from MPRIS.
- PyQt5 is distributed under GPL-3.0 (or a commercial license), so this project is released under **GPL-3.0-or-later**. External tools are invoked as separate processes and are not bundled. See [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) for license details.

## Known limitations and design constraints

- **Linux/X11 only:** relies on `wmctrl`, `xdotool` and `xprop`; Wayland is unsupported and untested. Windows and macOS are not implemented.
- **MPRIS is the source of truth for basic playback:** Smart Shuffle and some Spotify-specific states are not exposed by MPRIS (the HUD notes this in tooltips). Shuffle is a single on/off boolean.
- **Fixed-size custom-painted UI:** layout geometry is hand-positioned for the designed panel dimensions.
- **Single-file monolith:** intentionally preserved from the working build for this publishing release.
- **OAuth callback port:** the Redirect URI must match `http://127.0.0.1:8888/callback`; if port 8888 is occupied the fallback port cannot match a dashboard registration. No Client Secret or token logging is implemented.
- **No direct account-dialog entry point when already connected with all scopes:** disconnect via `spotify-cyber-hud --disconnect`; re-authorize via `--auth` or a feature prompt.
- **No auto-update, no global hotkey registration, no autostart installation, no tray icon.**
- **Web API and LRCLIB are external services:** endpoints, scopes and eligibility can change independently of this project.
- **Testing scope:** this release was validated with syntax/dependency checks, isolated installer/uninstaller tests, a headless smoke test of basic MPRIS functionality without credentials, config-permission checks, secret scans and documentation checks. Interactive visual checks on every desktop environment and real Spotify account actions were not performed as part of publishing.
