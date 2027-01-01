# Architecture

Wubby is a single-file PyQt5 desktop application (`src/wubby.py`, about 8,600 lines) plus a thin Linux packaging layer (installer, uninstaller, documentation and assets). The application builds on the verified working HUD and adds a built-in X11 global shortcut and hidden background-helper flow for `Win+Alt+M`. Current source SHA-256: `6827cbb92819058f84798fdab9cf7275d7a6821c9469204f37c5a7fef660df74`. It is 8,629 lines including comments and blank lines.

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
└──────────────┘                │          │                      │        Wubby        │
┌──────────────┐   subprocess   │          │                      │  (PyQt5 / Qt 5)     │
│ wmctrl,      │◄──────────────►│          │                      │                     │
│ xdotool,     │  X11 window    │          │                      │  - HUD widget       │
│ xprop, pgrep │  management    │          │                      │  - X11GlobalHotkey  │
└──────────────┘                │          │                      │  - Auth / API       │
┌──────────────┐   QProcess     │          │                      │  - Lyrics           │
│ cava         │◄──────────────►│          │                      │  - CavaFeed         │
└──────────────┘  (optional)    └──────────┘                      │  - Controller       │
                                                                  └───┬───────┬─────────┘
                  ┌───────────────────────────────────────────────────┘       │
                  │ HTTPS / QtNetwork                                         │ HTTPS (optional)
                  ▼                                                           ▼
        ┌──────────────────────┐                         ┌──────────────────────────────────┐
        │ Album art URL (MPRIS)│                         │ Spotify Web API                  │
        │ LRCLIB lyrics API    │                         │ OAuth: accounts.spotify.com      │
        └──────────────────────┘                         │ loopback callback 127.0.0.1:8888 │
                                                         └──────────────────────────────────┘

┌──────────────────────────────┐   AF_UNIX SOCK_DGRAM   ┌──────────────────────────────────┐
│ CLI: --toggle / --spotify /  │───────────────────────►│ Running helper (--daemon,        │
│ --disconnect / --start-helper│  ~/.cache/wubby.sock   │ optionally --hidden)             │
└──────────────────────────────┘                        │ toggles HUD, opens Spotify,      │
                                                        │ disconnects account              │
                                                        └──────────────┬───────────────────┘
                                                                       │ XGrabKey via ctypes
                                                                       ▼
                                                        ┌──────────────────────────────────┐
                                                        │ X11 server root window           │
                                                        │ Win+Alt+M (Mod4+Mod1+M)          │
                                                        └──────────────────────────────────┘
```

## Source layout inside `src/wubby.py`

| Area (approximate lines) | Responsibility |
| --- | --- |
| Constants and paths | `CONFIG_DIR`, `AUTH_FILE`, `STATE_FILE`, `SOCKET`, `HOTKEY_LABEL`/`HOTKEY_KEY`, OAuth endpoints, scopes, `REDIRECT_PORT=8888`, `REDIRECT_PATH=/callback`, `CLIENT_ID_ENV`, UI geometry, fonts |
| Process / window helpers | `run`, `mpris_ready`, `spotify_running`, `spotify_windows`, `hide_spotify`, `show_spotify` |
| Spotify Web API client | `SpotifyAuth` (local token store/refresh), `OAuthCallbackServer`, `spotify_pkce_login`, `SpotifyClient` (playlists, playback, library, playlists edits, devices) |
| Lyrics | `parse_lrc`, `fetch_lyrics` against LRCLIB (plain and synced LRC) |
| Rendering helpers | Panel paths, shadows, album-art palette extraction, blurred artwork, dynamic glass background, icon painting |
| Custom widgets | `AlbumArt`, `IconButton`, `VolumeSlider`, `SeekBar`, `SourcePill`, `SourceMenu`, `Visualizer`, `GlassAction`, `QuickMenu`, `DeviceMenu`, `TextInputDialog`, `AuthDialog` |
| Background feeds | `CavaFeed` (`QProcess` running `cava` with a temporary config; emits 0..1 bands), `Worker` / `spawn_worker` for network tasks |
| `HUD` | Main frameless window: UI composition, painting, timers, state, menus, overlays, actions, optional API calls, lyrics, artwork, window rules, hidden-mode timer pausing |
| `X11GlobalHotkey` | Standard-library `ctypes` binding to `libX11` for the built-in `Win+Alt+M` X11 global shortcut; daemon listener thread; queued Qt `activated` signal |
| `Controller` and `main` | Unix datagram socket controller, CLI handling (`--toggle`, `--spotify`, `--auth`, `--disconnect`, `--start-helper`, `--daemon [--hidden]`), background helper spawning |

## Runtime data flow

### 1. MPRIS playback (always available)

- A 1-second `QTimer` calls `HUD.refresh()`, which runs:

  ```text
  playerctl -p spotify metadata --format "{{status}}|||{{title}}|||{{artist}}|||{{album}}|||{{mpris:artUrl}}|||{{position}}|||{{mpris:length}}|||{{shuffle}}|||{{loop}}|||{{volume}}|||{{mpris:trackid}}|||{{xesam:url}}"
  ```

- The parsed fields drive the title/artist/album labels, progress bar interpolation (100 ms timer), shuffle/repeat/volume states, track identity and artwork URL.
- Control buttons invoke `playerctl -p spotify play-pause | next | previous | position <sec> | volume <0..1> | shuffle On|Off | loop None|Playlist|Track`.
- If `playerctl` reports no Spotify player, `ensure_spotify()` starts `spotify` if the process is absent and polls for an MPRIS session for roughly 30 seconds via `start_timer`, showing connection status in the HUD. This starts only when the HUD is shown, not when the hidden helper starts at login.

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

### 6. Local control socket, CLI and hidden helper

- The GUI process binds an `AF_UNIX` `SOCK_DGRAM` socket at `~/.cache/wubby.sock` (mode `0600`), removing a stale socket first. A `QSocketNotifier` handles commands:
  - `toggle` — show/hide the HUD
  - `spotify` — reveal/start native Spotify
  - `disconnect` — clear stored tokens and reset Web API state
  - `noop` — liveness probe used by `--start-helper`; ignored by the running helper
- CLI entry points:
  - `--toggle` sends `toggle` if the socket accepts it; otherwise it creates `~/.cache` if needed and spawns `python3 <script> --daemon` detached, which runs the normal GUI visible. The socket may instead belong to a hidden helper, in which case the helper shows the HUD.
  - `--start-helper` checks the socket with a `noop` probe; if no helper is running, it requires `DISPLAY`, spawns `python3 <script> --daemon --hidden` detached, waits up to 3 seconds for the socket to become ready and prints a status line. The installer calls this in a current X11 session.
  - `--spotify` sends `spotify` or falls back to `show_spotify()`.
  - `--disconnect` sends `disconnect` or clears `auth.json` directly.
  - `--auth` runs a terminal OAuth flow (`cli_auth`).
  - `--daemon` runs the GUI helper (`Controller`); adding `--hidden` starts it without showing the HUD. The installer's autostart entry runs `wubby --daemon --hidden`.
  - No arguments starts the GUI visible in the foreground.

### 7. X11 window integration and built-in shortcut

- The HUD uses `Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint`, translucent background and a fixed size (836×382 compact, taller when lyrics/expanded). "Always on top" describes stacking **while the HUD is visible**; visibility is controlled by `Win+Alt+M` or `--toggle`.
- A 350 ms guard timer minimises native Spotify windows (`wmctrl`, `xdotool`, `xprop`) while the HUD is visible and active, adding `skip_taskbar,skip_pager`. It is paused while the HUD is hidden, so a hidden background helper never minimises a user's normal Spotify window. The Spotify button sets `_native_exposed = True`, hides the HUD and restores/shows the native window.
- `apply_window_rules()` adds the "above" state with `wmctrl` and moves the HUD to all desktops using `xdotool set_desktop_for_window <winId> -1`.
- `HUD._set_live_timers(active)` starts/stops progress, refresh, native-guard and suppression timers. `Controller(start_hidden=True)` constructs `HUD(start_hidden=True)` and calls `enter_hidden_mode()` so the login helper idles without polling `playerctl`, starting `cava`, bootstrapping the Web API or touching Spotify windows; its initial refresh, cava sync and pending Web API bootstrap are deferred until the first `show_hud()`, which restarts those timers and refreshes metadata. `hideEvent()` pauses the timers again when the HUD is hidden.
- **Global shortcut:** `X11GlobalHotkey` loads `libX11` via `ctypes` (`libX11.so.6`), opens a private Xlib display connection in a daemon thread and calls `XGrabKey` on the root window for `M` with `Mod1Mask` (Alt) + `Mod4Mask` (Win/Super/Meta), plus Caps Lock (`LockMask`) and Num Lock (`Mod2Mask`) variants. It uses `XkbSetDetectableAutoRepeat` when available and a keycode/pressed-state guard so one physical press toggles once. KeyPress events are read with `select()` on the X connection fd and converted to a queued Qt `activated` signal connected to `HUD.toggle` on the main thread. Only the `Win+Alt+M` keycode/modifiers are grabbed; no other keys are read.
- If Xlib is unavailable, `DISPLAY` is unset, or the key combination is already grabbed by another client (`BadAccess` captured by a process-wide Xlib error handler), registration fails non-fatally: Wubby logs a warning to stderr (and therefore `~/.cache/wubby.log` for the helper) explaining how to bind `wubby --toggle` manually, while basic mode continues to work.
- On `QApplication.aboutToQuit`, the hotkey thread is stopped and the key is ungrabbed; if the process dies, the X server releases the grab automatically. The UI shows no widget for the shortcut; `Win+Alt+M` is fixed for this release.

## Storage and permissions

| Path | Written by | Contents | Protection |
| --- | --- | --- | --- |
| `~/.config/wubby/auth.json` | `SpotifyAuth.save()` | Client ID, OAuth tokens, expiry, scopes, profile summary, Liked Songs playlist ID | Directory created `0700`; temp file opened `0600`, chmod `0600`, atomic `os.replace` |
| `~/.config/wubby/state.json` | `HUD._save_playlist_state()` | Recent playlist keys, last playback context key, visualizer enabled | Same safe pattern: `0700` dir, `0600` temp + replace |
| `~/.config/autostart/wubby.desktop` | `installer/linux/install.sh` | XDG autostart entry running `wubby --daemon --hidden`; contains no secrets | `0644`, installer-generated; removed by uninstaller |
| `~/.local/share/applications/wubby.desktop` | `installer/linux/install.sh` | Application-menu launcher running `wubby --toggle` | `0644`; removed by uninstaller |
| `~/.cache/wubby.sock` | `Controller` | Local control socket | `chmod 0600` |
| `~/.cache/wubby.log` | CLI `--toggle`/`--start-helper` launch | stdout/stderr of background helper, including shortcut warnings | User's default umask |
| `/tmp/wubby-cava-*.conf` (transient) | `CavaFeed` | Temporary cava config (no user secrets) | Removed when cava stops |

The app does not create configuration directories at import time; it creates them lazily when saving auth or state, using `mkdir(parents=True, exist_ok=True)` and restrictive modes.

## Dependencies and licensing

- **Runtime code:** Python 3 standard library only (including `ctypes`, `select`, `socket`, `subprocess`), plus **PyQt5** (QtCore, QtGui, QtNetwork, QtWidgets).
- **System library:** **libX11** is loaded dynamically via `ctypes` for the built-in `Win+Alt+M` global shortcut. It is not a Python package and is not bundled; it is already present on X11 desktops. Xlib is licensed under the X11/MIT-style license.
- **External processes:** `playerctl`, `wmctrl`, `xdotool`, `xprop`, `pgrep`, `spotify`, optional `cava`.
- **Services:** Spotify Web API / Accounts (optional), LRCLIB (optional lyrics), album artwork URLs from MPRIS.
- PyQt5 is distributed under GPL-3.0 (or a commercial license), so this project is released under **GPL-3.0-or-later**. External tools and libX11 are used as separate system components and are not bundled. See [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) for license details.

## Known limitations and design constraints

- **Linux/X11 only:** relies on `wmctrl`, `xdotool`, `xprop` and `libX11`; Wayland is unsupported and untested. Windows and macOS are not implemented.
- **Fixed built-in shortcut:** this release hard-codes `Win+Alt+M` (`Super+Alt+M`); there is no settings UI or environment variable to change it. If another client already owns the combination, Wubby logs a warning and a manual desktop shortcut to `wubby --toggle` can be used instead.
- **Autostart depends on an XDG-compliant desktop:** the login autostart entry follows the XDG autostart convention (`~/.config/autostart/wubby.desktop`), tested functionally under a nested X11 server. Desktop environments that ignore XDG autostart can run `wubby --start-helper` or `wubby --daemon --hidden` from their own startup mechanism.
- **MPRIS is the source of truth for basic playback:** Smart Shuffle and some Spotify-specific states are not exposed by MPRIS (the HUD notes this in tooltips). Shuffle is a single on/off boolean.
- **Fixed-size custom-painted UI:** layout geometry is hand-positioned for the designed panel dimensions.
- **Single-file monolith:** intentionally preserved from the working build.
- **OAuth callback port:** the Redirect URI must match `http://127.0.0.1:8888/callback`; if port 8888 is occupied the fallback port cannot match a dashboard registration. No Client Secret or token logging is implemented.
- **No direct account-dialog entry point when already connected with all scopes:** disconnect via `wubby --disconnect`; re-authorize via `--auth` or a feature prompt.
- **No auto-update and no tray icon.** A hidden background helper remains running between toggles so `Win+Alt+M` stays registered; uninstaller removes autostart but does not kill an already-running helper (it exits when its X session ends).
- **Web API and LRCLIB are external services:** endpoints, scopes and eligibility can change independently of this project.
- **Testing scope:** this release was validated with syntax/dependency checks, isolated installer/uninstaller tests, nested-X11 (`Xephyr`) tests of the hidden helper and `Win+Alt+M` show/hide flow, offscreen Qt smoke tests, source-archive checks, secret scans and documentation link/image checks. Real Spotify account authorization actions, live LRCLIB/cava behaviour, other desktop environments and Wayland were not manually validated in this release.
