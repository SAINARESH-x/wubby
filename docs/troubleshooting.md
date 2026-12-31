# Troubleshooting

This guide covers the Linux (X11) beta. When sharing diagnostic output publicly, **never include** `~/.config/spotify-cyber-hud/auth.json`, `state.json`, OAuth tokens, your Client ID or screenshots showing them.

## First checks

```bash
# Running an X11 session? (Expected: x11)
echo "$XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP"

# Required commands present?
command -v python3 playerctl wmctrl xdotool xprop pgrep spotify

# PyQt5 importable?
python3 -c "import PyQt5.QtCore, PyQt5.QtWidgets; print('PyQt5 OK')"

# Is Spotify exposing MPRIS?
playerctl -p spotify status

# Dependency check from the repository folder
./installer/linux/install.sh --check
```

Runtime log (created when started through `--toggle`): `~/.cache/spotify-cyber-hud.log`.

---

## The installer reports missing dependencies

The installer never installs packages. Install the missing tools with your distribution's package manager, then run the installer again. Required: Python 3.8+, PyQt5, `playerctl`, `wmctrl`, `xdotool`, `xprop`, `pgrep`, and the Spotify desktop client (`spotify` command). See [Installation](installation.md#dependencies) for package names.

The check for `spotify` only verifies that the command exists on your `PATH`. The Spotify desktop client itself must also provide MPRIS; test with `playerctl -p spotify status` while Spotify is running.

---

## Nothing happens when I launch the HUD

1. Run from a terminal to see errors:

   ```bash
   ~/.local/bin/spotify-cyber-hud
   ```

   Press `Ctrl+C` to stop this foreground instance. If you previously started the background helper, stop it or log out and back in before debugging in the foreground, so two instances don't compete for the control socket.

2. Check the background helper log:

   ```bash
   tail -n 50 ~/.cache/spotify-cyber-hud.log
   ```

3. Confirm you are in an **X11** session. The HUD uses `wmctrl`, `xdotool` and `xprop`; Wayland is not supported in this release.

4. Check the helper process:

   ```bash
   pgrep -af spotify-cyber-hud
   ```

   Toggle it with `~/.local/bin/spotify-cyber-hud --toggle`. If the socket is stale after a crash, a new toggle should start a fresh helper; if needed, log out and back in.

---

## Wayland session

**Wayland is not supported or tested.** The HUD relies on X11 utilities (`wmctrl`, `xdotool`, `xprop`) and window-manager behaviour verified on KDE Plasma X11. Under Wayland, window control, always-on-top or global toggling may fail. Log in to an **X11/Xorg session** from your display manager's session menu. XWayland has not been validated and is not claimed to work.

---

## HUD opens but shows "Spotify is not connected" / "MPRIS CONNECTION FAILED"

- Start the Spotify desktop client and log in. The HUD attempts to start `spotify` automatically when it is missing.
- Verify the `spotify` command exists and starts the desktop client:

  ```bash
  command -v spotify
  playerctl -p spotify status
  ```

  You should see a status such as `Playing` or `Paused` when a track is active. If `playerctl` reports "No players found", Spotify is not exposing MPRIS (or `playerctl` is not installed).
- Give Spotify a few seconds after startup; the HUD polls for up to about 30 seconds before showing a connection failure.
- Close any duplicate/foreground test instance of the HUD, then toggle the HUD again.
- Snap/Flatpak or other sandboxed Spotify builds are untested; MPRIS or the `spotify` command may behave differently.

---

## HUD window is invisible, behind other windows, or toggles oddly

- The HUD is frameless and uses `Qt.Tool`, "always on top" and X11 helpers to stay above other windows and on all virtual desktops. These tricks are sensitive to the window manager and are only tested on **KDE Plasma 5.27 (X11)**.
- Press your shortcut again or run `~/.local/bin/spotify-cyber-hud --toggle` to show/hide it.
- If you use multiple monitors or changed desktop layouts, the HUD may appear on another screen or virtual desktop. Check other desktops.
- Make sure the helper is not stuck: check `pgrep -af spotify-cyber-hud`; if needed log out and back in, then launch again.

---

## Application-menu launcher missing or has no icon

```bash
ls -l ~/.local/share/applications/spotify-cyber-hud.desktop
ls -l ~/.local/share/icons/hicolor/scalable/apps/spotify-cyber-hud.svg
update-desktop-database ~/.local/share/applications 2>/dev/null || true
```

Log out and back in if your application menu does not refresh immediately. The launcher runs `~/.local/bin/spotify-cyber-hud --toggle`. Re-run `./installer/linux/install.sh` if the files are missing (omit `--no-desktop`).

---

## `spotify-cyber-hud: command not found`

The installer places the binary in `~/.local/bin`, which is not always on `PATH`. Use the full path:

```bash
~/.local/bin/spotify-cyber-hud --toggle
```

Or add `~/.local/bin` to `PATH` in your shell configuration yourself. The desktop launcher and suggested global shortcut use the full path, so they work without changing `PATH`.

---

## Global shortcut does nothing

- The HUD does not register a global shortcut. Bind your desktop's custom shortcut to the full command `~/.local/bin/spotify-cyber-hud --toggle`.
- Verify the command works from a terminal first.
- Some desktop shortcut settings require an absolute path and no `~`; use `/home/<you>/.local/bin/spotify-cyber-hud --toggle`.
- The first press starts the background helper and shows the HUD; later presses toggle visibility.

---

## Album artwork or colours are missing

- Artwork comes from the `mpris:artUrl` reported by Spotify. If it is a remote URL, the HUD downloads it with Qt; if it is a local `file://` path, it loads it locally. Offline or missing artwork falls back to the neutral glass theme.
- This does not affect playback controls.
- Some tracks (for example local files without embedded art) have no artwork.

---

## Lyrics are unavailable

- Lyrics are fetched from [LRCLIB](https://lrclib.net) only when the lyrics view is open; no Spotify credentials are involved. An internet connection is required.
- Podcast episodes and local files return a "no lyrics" message by design.
- LRCLIB may have no match, may rate-limit requests, or may be temporarily unreachable. Click the lyrics message to retry.
- Synced lyrics follow playback position; unsynced lyrics can be scrolled with the mouse wheel.

---

## Visualizer stays as simple activity bars

- Install `cava` for audio-reactive bars. Without `cava`, the HUD uses activity bars as a fallback.
- `cava` reads the default PulseAudio/PipeWire monitor. If audio monitoring is blocked or misconfigured in your session, `cava` will fail and the HUD falls back to activity bars.
- Test `cava` directly in a terminal with your audio playing; troubleshooting `cava` itself is outside this project.
- You can toggle the visualizer in the expanded settings panel.

---

## Text looks different

The HUD requests the **Ubuntu Sans** font. If it is not installed, Qt falls back to a default font and spacing may differ slightly. Install Ubuntu Sans from your distribution if available (for example `fonts-ubuntu` on Debian/Ubuntu/Mint) or leave the fallback.

---

## Spotify account connection problems

### Spotify says the Redirect URI is invalid

Register this exact Redirect URI in your personal app's settings:

```text
http://127.0.0.1:8888/callback
```

Check for `https`, `localhost`, a trailing slash or a different port. Save the dashboard change before retrying.

### Authorization succeeds in the browser but the HUD doesn't connect

- Ensure port `8888` is free. The HUD falls back to a random loopback port if `8888` is busy, but Spotify requires the exact registered Redirect URI, so the exchange will fail. Find the listener with `ss -ltnp 'sport = :8888'` (or `lsof -i :8888`) and stop that service, then retry.
- Confirm you are running the current release and your browser redirected to `http://127.0.0.1:8888/callback` and showed "Spotify connected".
- Run `~/.local/bin/spotify-cyber-hud --auth` in a terminal to see clearer status messages.

### "That doesn't look like a valid Spotify Client ID"

Copy only the Client ID from your app's settings page, not the Client Secret or surrounding text. IDs are 32 alphanumeric characters.

### "Spotify permissions are missing — reconnect your account"

Reconnect so Spotify grants the scopes the app requests:

```bash
~/.local/bin/spotify-cyber-hud --auth
```

If the UI shows a **Reconnect** button in the account dialog, that also works. To start fresh, run `--disconnect` and then `--auth`.

### "This action needs Spotify Premium"

Spotify returned HTTP 403 indicating Premium is required for that playback action (for example playback control or device transfer). The HUD cannot bypass Spotify's account restrictions.

### Playlists are empty or playback source stays generic

- Playback source labels, playlist lists and Liked Songs require a connected Spotify account. Without one, the HUD deliberately stays in MPRIS-only mode.
- If connected, open the source pill to refresh playlists; check your network connection.
- Very new or renamed Spotify Web API behaviour may require an updated release; report the issue without sharing tokens.

### Disconnecting does not seem to work

Run:

```bash
~/.local/bin/spotify-cyber-hud --disconnect
```

If the HUD's background helper is running, this sends a local socket command and clears tokens; otherwise it clears `auth.json` directly. If the HUD was launched in the foreground, stop it and restart so its in-memory state is cleared. To remove all preferences and tokens at once, quit the HUD and run the uninstaller with `--purge`.

---

## Uninstall questions

- The default uninstaller keeps `~/.config/spotify-cyber-hud` (preferences and tokens). Use `--purge` to remove it after confirmation.
- If the HUD process is still running, the uninstaller warns but does **not** kill it. Log out and back in, or stop the process manually; until then the already-running process remains in memory.
- Backup copies `~/.local/bin/spotify-cyber-hud.bak.*` are intentionally preserved and listed by the uninstaller. Remove them yourself when you no longer need them.
- A stale socket/log may be removed by the uninstaller; they are recreated on demand if you reinstall.

---

## Privacy reminders when asking for help

Please do not attach or paste:

- `~/.config/spotify-cyber-hud/auth.json` (contains OAuth tokens and your Client ID)
- `~/.config/spotify-cyber-hud/state.json` (personal listening state)
- Screenshots showing your Client ID, account name or private playlist names

Safe details to include: your distribution and desktop environment, X11 or Wayland, app version/release, exact error messages, and relevant terminal output after removing personal information.
