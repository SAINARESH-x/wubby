<p align="center">
  <img src="assets/wubby.svg" width="112" alt="Wubby icon">
</p>

<h1 align="center">Wubby</h1>

<p align="center">
  A smoked-glass Spotify controller for Linux desktops — press <strong>Win+Alt+M</strong> to show or hide it.<br>
  <strong>Linux beta v0.3.0</strong> &nbsp;·&nbsp; Windows: <strong>Coming Soon</strong> &nbsp;·&nbsp; macOS: <strong>Coming Soon</strong>
</p>

> **Independent community project.** Wubby is not affiliated with, endorsed by, or sponsored by Spotify AB. Spotify is a trademark of Spotify AB.

Wubby puts Spotify playback into a compact, frameless glass panel that sits above your windows while it is open and tints itself from the current album artwork. It is shortcut-first: after installation, a quiet background helper listens for **Win+Alt+M** (`Super+Alt+M`) so you can toggle the HUD on and off from anywhere on your desktop. Playback controls, track details and artwork come from **MPRIS** through `playerctl`, so the HUD works **without any Spotify Developer account or credentials**. If you want playlist browsing, Liked Songs and Connect device switching, you can optionally connect your own free Spotify Developer app using OAuth 2.0 with PKCE.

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

*Wubby's compact HUD showing a connected Spotify session on Linux (X11), with album-art theming, playback source, controls, seek bar, volume and visualizer. Press `Win+Alt+M` to show or hide it.*

---

## Features

### Shortcut-driven desktop HUD

- **Built-in global shortcut** — after installation, press **`Win+Alt+M`** (`Super+Alt+M`) to show Wubby and press it again to hide it. No manual keyboard-shortcut setup is required.
- **Ready after installation** — the installer adds a hidden login autostart helper (`~/.config/autostart/wubby.desktop`) and, in an X11 session, starts the hidden helper immediately so the shortcut works right away. The helper registers the shortcut itself through X11 `libX11`.
- **Shown only when you want it** — while the HUD is hidden, its polling and Spotify-window guard timers are paused. While the HUD is visible, it stays above other windows and on every virtual desktop, and the native Spotify window stays minimised until you press the Spotify button.
- **No extra Python packages** — the global shortcut uses the system `libX11` through Python's standard-library `ctypes`; no `xlib` module or third-party hotkey daemon is needed.

### Works out of the box with MPRIS (no Spotify credentials needed)

- **Playback controls** — play/pause, previous/next, seek, volume/mute, shuffle and repeat.
- **Now playing** — track title, artist, album and album artwork.
- **Album-art theming** — the glass panel and accent colours are extracted from the artwork, with a neutral fallback.
- **Lyrics** — synced or plain lyrics from [LRCLIB](https://lrclib.net) when you open the lyrics view (requires internet; no account or API key).
- **Visualizer** — activity bars by default, or audio-reactive bars through optional `cava`.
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
- The system **`libX11`** library (already present on X11 desktops and required by PyQt5's X11 backend). Wubby uses it for the built-in `Win+Alt+M` shortcut.
- **Spotify desktop client for Linux**, installed so the `spotify` command is on your `PATH` and MPRIS is available.
- Required command-line tools: **`playerctl`**, **`wmctrl`**, **`xdotool`**, **`xprop`**, **`pgrep`**.
- Optional: **`cava`** for the audio-reactive visualizer, the **Ubuntu Sans** font for the intended typography (falls back to your default font), and an internet connection for lyrics/artwork.

On Debian, Ubuntu or Linux Mint, install the required packages with:

```bash
sudo apt install python3 python3-pyqt5 libx11-6 playerctl wmctrl xdotool x11-utils procps
```

Package names for Fedora and Arch, plus full details, are in [`docs/installation.md`](docs/installation.md). The installer **never** runs `sudo` or installs packages for you.

### Install

```bash
git clone https://github.com/SAINARESH-x/wubby.git
cd wubby
./installer/linux/install.sh
```

The installer checks dependencies, installs the application to `~/.local/bin/wubby`, and adds a **Wubby** launcher and icon to your application menu. An existing differing binary is backed up first as `wubby.bak.<timestamp>`.

By default it also:

- installs `~/.config/autostart/wubby.desktop`, which starts the hidden background helper at future logins so `Win+Alt+M` is available immediately; and
- in a current X11 session, starts that hidden background helper now so `Win+Alt+M` works without logging out.

Use `./installer/linux/install.sh --no-autostart` if you prefer to start Wubby yourself (the shortcut then works only after Wubby is running). Use `--no-desktop` to skip the menu launcher and icon. Run `./installer/linux/install.sh --check` to check dependencies without installing anything.

### Toggle with Win+Alt+M

Once installed in an X11 session, Wubby's background helper runs hidden and listens for the global shortcut:

```text
Win+Alt+M        (also written Super+Alt+M or Meta+Alt+M)
```

- **First press:** shows the HUD (and starts Spotify if no MPRIS session is available).
- **Next press:** hides the HUD again. The background helper stays running so the shortcut keeps working.
- **No extra setup:** you do not need to add a custom desktop shortcut. Wubby registers `Win+Alt+M` as an X11 global hotkey itself.

You can still launch or toggle the HUD manually at any time:

```bash
~/.local/bin/wubby --toggle
```

Or choose **Wubby** from your application menu.

**If `Win+Alt+M` is already taken:** the desktop or another application may already own that key combination. Wubby keeps running, writes a warning to `~/.cache/wubby.log`, and leaves basic functionality working. Free the key combination, or add a manual fallback shortcut in your desktop's custom keyboard settings that runs `~/.local/bin/wubby --toggle`. For example, on KDE Plasma: *System Settings → Shortcuts → Custom → Edit → New → Global Shortcut → Command or Script*.

The helper starts hidden and starts automatically at login. If you need to see startup diagnostics, check:

```bash
tail -n 50 ~/.cache/wubby.log
```

### Uninstall

From the repository folder:

```bash
./installer/linux/uninstall.sh
```

This removes the application, launcher, icon, login autostart entry and runtime cache files, while **keeping** your configuration and saved Spotify tokens in `~/.config/wubby`. To remove those too, run `./installer/linux/uninstall.sh --purge` (it asks for confirmation first). A running background helper is reported but not killed; log out and back in (or stop it manually) to remove it from memory.

---

## Optional Spotify Developer setup

You do **not** need a Spotify Developer account for the HUD to work. Connecting your own free personal Spotify app unlocks playlists, Liked Songs, playlist editing and Connect device switching.

> **About the visuals below:** these are original step-by-step **illustrative mockups** generated for Wubby — not screenshots of Spotify's live dashboard. Spotify's labels and layout can change; follow the field-by-field instructions in the [complete setup guide](docs/spotify-developer-setup.md) if anything differs.

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/guides/spotify-01-dashboard.png" width="100%" alt="Step 1 mockup: click Create app on the Spotify Developer Dashboard">
      <br><sub><strong>Step 1.</strong> Open the Dashboard, log in and click <strong>Create app</strong>.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="assets/guides/spotify-02-create-app.png" width="100%" alt="Step 2 mockup: fill App name, description, Redirect URI and select Web API">
      <br><sub><strong>Step 2.</strong> Fill in the Create app form: name, description, exact Redirect URI and <strong>Web API</strong>.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/guides/spotify-03-client-id.png" width="100%" alt="Step 3 mockup: copy the Client ID and do not copy the Client Secret">
      <br><sub><strong>Step 3.</strong> Copy the <strong>Client ID</strong>. Never copy the Client Secret.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="assets/guides/spotify-04-settings-redirect.png" width="100%" alt="Step 4 mockup: add the Redirect URI in app settings and save">
      <br><sub><strong>Step 4.</strong> In Settings, add the exact Redirect URI and click <strong>Save</strong>.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/guides/spotify-05-wubby-client-id.png" width="100%" alt="Step 5 mockup: paste the Client ID into Wubby's Connect Spotify dialog">
      <br><sub><strong>Step 5.</strong> In Wubby, choose <strong>Connect Spotify…</strong> and paste the Client ID.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="assets/guides/spotify-06-authorize.png" width="100%" alt="Step 6 mockup: approve Spotify permissions in the browser and return to Wubby">
      <br><sub><strong>Step 6.</strong> Approve access in the browser and return to Wubby.</sub>
    </td>
  </tr>
</table>

### Field-by-field checklist

| Dashboard field / action | What to enter / do |
| --- | --- |
| **Where** | <https://developer.spotify.com/dashboard> — log in with the same Spotify account you use in the desktop app. Accept the Developer Terms if prompted. |
| **Create app** | Click **Create app** (older wording: **Create an app**). |
| **App name** | Any private name, for example `Wubby Personal`. Avoid using “Spotify” in the name. |
| **App description** | A short private description, for example `Personal controller HUD for my own playback`. |
| **Website** (optional) | Leave blank — Wubby does not need it. |
| **Redirect URI** | Enter exactly `http://127.0.0.1:8888/callback` — `http` (not `https`), `127.0.0.1` (not `localhost`), port `8888`, path `/callback`, **no trailing slash**. |
| **Which API/SDKs are you planning to use?** | Select **Web API** only. |
| **Terms** | Accept Spotify's Developer Terms / Branding Guidelines if the form asks, then click **Save** / **Create**. |
| **Client ID** | On the app overview, click **Copy** next to **Client ID** (normally 32 letters/numbers). This identifier is what Wubby needs. |
| **Client Secret** | **Do not copy or use it.** Wubby never asks for a Client Secret. Ignore it and never share it. |
| **Redirect URIs in Settings** | If you added the URI at creation, verify it is listed. Otherwise open **Settings**, add `http://127.0.0.1:8888/callback`, click **Add** if shown, and click **Save**. |
| **Development Mode / User Management** | New apps may be limited to allowlisted accounts. If Spotify prompts you, open **User Management** and add your own Spotify account's name and email. |
| **Connect in Wubby** | Click the HUD's top source pill → **Connect Spotify…** (or run `~/.local/bin/wubby --auth`), paste the **Client ID**, and click **Connect**. Do **not** paste the Client Secret. |
| **Browser authorization** | Log in if asked, review the requested permissions, click **Agree** / approve, then return to Wubby. The callback tab shows **Spotify connected** when it succeeds. |

After connecting, the top pill lists your playlists and Liked Songs, the playback source becomes specific, and the heart and Track Actions buttons can edit Liked Songs and playlists. Keep port `8888` free while authorizing; if another service is using it, stop that service before trying again. Credentials are stored only on this computer in `~/.config/wubby/auth.json` with owner-only permissions (`0600` inside a `0700` directory) and are never logged.

Each user is responsible for their own Spotify Developer application and for complying with Spotify's applicable developer terms and policies. This project does not describe this setup as a workaround for Spotify's restrictions and does not guarantee eligibility for unrestricted public access. See the complete step-by-step guide with full-size visuals and troubleshooting: [`docs/spotify-developer-setup.md`](docs/spotify-developer-setup.md).

---

## Usage and keyboard shortcuts

### Global shortcut (works anywhere on the desktop)

| Shortcut | Action |
| --- | --- |
| `Win+Alt+M` (`Super+Alt+M`) | Show or hide the Wubby HUD. Registered automatically by the running background helper or foreground app. |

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
| `wubby --start-helper` | Start the hidden background helper (and its `Win+Alt+M` shortcut) if it is not already running |
| `wubby --spotify` | Reveal the native Spotify window, or start Spotify |
| `wubby --auth` | Run the optional Spotify Web API authorization flow in a terminal |
| `wubby --disconnect` | Remove saved Spotify tokens (and notify a running HUD) |
| `wubby --daemon --hidden` | Hidden helper entry point used by autostart and `--start-helper`; registers `Win+Alt+M` and waits without showing the HUD |

Running `wubby` with no arguments starts the HUD in the foreground (useful for debugging). The login autostart entry runs `wubby --daemon --hidden`: it starts the helper without showing the HUD and waits for `Win+Alt+M`.

---

## Dependencies and compatibility

| Component | Required? | Notes |
| --- | --- | --- |
| Linux with X11 | Required | Uses `wmctrl`, `xdotool`, `xprop` and X11 `libX11`; Wayland is not supported or tested |
| Python 3.8+ | Required | Developed and tested with Python 3.12.3 |
| PyQt5 5.15+ | Required | Tested with PyQt5 5.15.10 / Qt 5.15.13 |
| `libX11` (system library) | Required | Used via standard-library `ctypes` for the built-in `Win+Alt+M` shortcut |
| Spotify desktop client | Required | Must provide `spotify` and MPRIS |
| `playerctl` | Required | MPRIS metadata and playback control |
| `wmctrl`, `xdotool`, `xprop` | Required | X11 window management helpers |
| `pgrep` (procps) | Required | Process detection |
| `cava` | Optional | Audio-reactive visualizer; activity bars are used when unavailable |
| Ubuntu Sans font | Optional | Falls back to the system default font |
| Spotify Developer Client ID | Optional | Only for playlists, Liked Songs, playlist editing and Connect devices |

**Tested environment for v0.3.0:** Linux Mint 22.3, KDE Plasma 5.27.12 on X11, Python 3.12.3, PyQt5 5.15.10 (Qt 5.15.13), playerctl 2.4.1, wmctrl 1.07, xdotool 3.20160805.1, xprop 1.2.6, procps 4.0.4, cava 0.7.4, Ubuntu Sans installed. The built-in shortcut show/hide flow was verified under a nested X11 server (Xephyr) and in isolated installer tests.

**Not provided in v0.3.0:** no AppImage, `.deb`, `.rpm`, Flatpak or Snap package is built or claimed. Linux installation is from source using the included script. Windows and macOS are not implemented.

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

# Is the hidden background helper running, and did Win+Alt+M register?
pgrep -af 'wubby.*--daemon'
tail -n 50 ~/.cache/wubby.log
```

Common causes: a Wayland session, missing X11 helpers, `Win+Alt+M` already owned by another application, Spotify not running yet, `~/.local/bin` not on `PATH`, port `8888` already in use during Spotify authorization, or a Redirect URI that does not exactly match `http://127.0.0.1:8888/callback`. See [`docs/troubleshooting.md`](docs/troubleshooting.md) for detailed fixes.

Runtime log: `~/.cache/wubby.log`.

---

## Privacy and security

- **No telemetry or analytics.** The project does not include crash reporting, tracking or update pings.
- **Global shortcut stays local.** Wubby uses X11 `libX11` to grab only the `Win+Alt+M` key combination while its helper or foreground app is running. It does not read other keystrokes or send shortcut events anywhere.
- **Basic mode is local.** With no Spotify credentials, playback data comes from Spotify's MPRIS interface via `playerctl`. Album artwork is loaded from the URL (or local file) Spotify reports through MPRIS. Lyrics are requested from `https://lrclib.net` only when you open lyrics.
- **Optional Web API access uses PKCE.** The app uses OAuth 2.0 Authorization Code + PKCE (`S256`) with a loopback-only listener on `127.0.0.1:8888/callback` and validates the OAuth `state`. No Client Secret is used, requested or stored. The Client ID is a public identifier; never paste a Client Secret into Wubby.
- **Credentials stay local.** Your Client ID, access token, refresh token and profile summary are stored in `~/.config/wubby/auth.json` with mode `0600` inside a `0700` directory. HUD preferences are in `state.json` with mode `0600`. The local control socket `~/.cache/wubby.sock` is also `0600`.
- **Never share `auth.json`.** Treat tokens and your personal Client ID as private. Do not paste them into issues, screenshots or chat. Use `~/.local/bin/wubby --disconnect` to remove stored tokens.
- **No Spotify branding or secrets are bundled.** The Wubby icon is an original project asset; the README screenshot is an authentic capture that incidentally includes third-party album artwork and browser interface elements. The Spotify Developer setup visuals in `assets/guides/` are original illustrative mockups generated for this project, not Spotify screenshots. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). No Client ID, token or personal configuration is included.

More detail: [`docs/architecture.md`](docs/architecture.md) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

## Contributing

Bug reports, documentation improvements and focused pull requests are welcome. Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) first, and never include tokens, credentials, personal configuration or screenshots containing them.

---

## License and disclaimer

This project is licensed under the **GNU General Public License v3.0 or later** (`GPL-3.0-or-later`). See [`LICENSE`](LICENSE) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

This is an **independent community project**. It is **not affiliated with, endorsed by, or sponsored by Spotify AB**. "Spotify" is a trademark of Spotify AB and is used only to describe interoperability. The software is provided "as is", without warranty of any kind; see the license for details. Use of Spotify's services is governed by Spotify's own terms and policies.
