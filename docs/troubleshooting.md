# Troubleshooting

This guide covers the Linux (X11) beta. When sharing diagnostic output publicly, **never include** `~/.config/wubby/auth.json`, `state.json`, OAuth tokens, your Client ID or screenshots showing them.

## First checks

```bash
# Running an X11 session? (Expected: x11)
echo "$XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP"

# Required commands and libraries present?
command -v python3 playerctl wmctrl xdotool xprop pgrep spotify
python3 -c "import ctypes; ctypes.CDLL('libX11.so.6'); print('libX11 OK')"

# PyQt5 importable?
python3 -c "import PyQt5.QtCore, PyQt5.QtWidgets; print('PyQt5 OK')"

# Is Spotify exposing MPRIS?
playerctl -p spotify status

# Is the hidden Win+Alt+M helper running?
pgrep -af 'wubby.*--daemon'

# Dependency check from the repository folder
./installer/linux/install.sh --check
```

Runtime log (created when started through `--toggle`, `--start-helper` or the login autostart entry): `~/.cache/wubby.log`.

---

## The installer reports missing dependencies

The installer never installs packages. Install the missing tools with your distribution's package manager, then run the installer again. Required: Python 3.8+, PyQt5, `libX11` (`libx11-6` on Debian/Ubuntu/Mint, usually already installed), `playerctl`, `wmctrl`, `xdotool`, `xprop`, `pgrep`, and the Spotify desktop client (`spotify` command). See [Installation](installation.md#dependencies) for package names.

The check for `spotify` only verifies that the command exists on your `PATH`. The Spotify desktop client itself must also provide MPRIS; test with `playerctl -p spotify status` while Spotify is running.

---

## Win+Alt+M does nothing

Wubby registers the global shortcut itself through X11 `libX11` while its background helper (or a foreground Wubby instance) is running. It does **not** need a manual desktop shortcut, but the helper must be running.

1. Confirm you are in an **X11** session, not Wayland:

   ```bash
   echo "$XDG_SESSION_TYPE"
   ```

   The built-in global shortcut only works on X11. Wayland is not supported in this release.

2. Confirm a helper is running and start it if needed:

   ```bash
   pgrep -af 'wubby.*--daemon'
   ~/.local/bin/wubby --start-helper
   ```

   `--start-helper` prints whether the helper was already running or was started. It requires `DISPLAY` to point to an X11 display.

3. Check the helper log for the shortcut registration line or a warning:

   ```bash
   tail -n 50 ~/.cache/wubby.log
   ```

   A normal hidden start looks like:

   ```text
   Wubby: background helper started hidden; press Win+Alt+M to toggle the HUD.
   ```

   If registration failed, the log contains a warning such as:

   ```text
   Wubby: global shortcut Win+Alt+M is unavailable (Win+Alt+M is already grabbed by another application).
   ```

4. **If another application already owns `Win+Alt+M`:** free the shortcut in that application (or choose a different shortcut there), then restart the Wubby helper (log out and back in, or stop the helper manually and run `~/.local/bin/wubby --start-helper`). X11 allows only one client to grab a key combination.

5. **Manual fallback:** bind another desktop shortcut to the full command below. This still works even if the built-in shortcut is unavailable (for example, if another app owns `Win+Alt+M`).

   ```bash
   ~/.local/bin/wubby --toggle
   ```

   - **KDE Plasma (tested):** System Settings → Shortcuts → Custom → Edit → New → Global Shortcut → Command or Script.
   - **GNOME:** Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts.
   - Other desktops have an equivalent custom-shortcut setting.

   Some desktop shortcut settings require an absolute path and no `~`; use `/home/<you>/.local/bin/wubby --toggle`. Verify the command works from a terminal first. The first press starts the helper and shows the HUD if none is running; later presses toggle visibility.

6. If you installed with `--no-autostart`, no helper starts at login. Launch Wubby once (`~/.local/bin/wubby --toggle`, the application-menu launcher, or `~/.local/bin/wubby --start-helper`); `Win+Alt+M` works once Wubby is running.

7. If the helper is running but only the first press works, make sure you are pressing **Win (Super/Meta) + Alt + M** and not a different combination. Keyboard layouts map the physical `M` key; try `Super+Alt+M` explicitly.

---

## Nothing happens when I launch the HUD

1. Run from a terminal to see errors:

   ```bash
   ~/.local/bin/wubby
   ```

   Press `Ctrl+C` to stop this foreground instance. If a hidden background helper is already running, stop it first or log out and back in before debugging in the foreground, so two instances don't compete for the control socket and the `Win+Alt+M` grab.

2. Check the background helper log:

   ```bash
   tail -n 50 ~/.cache/wubby.log
   ```

3. Confirm you are in an **X11** session. The HUD uses `wmctrl`, `xdotool`, `xprop` and `libX11`; Wayland is not supported in this release.

4. Check the helper process:

   ```bash
   pgrep -af wubby
   ```

   Toggle it with `~/.local/bin/wubby --toggle`. If the socket is stale after a crash, a new toggle should start a fresh helper; if needed, log out and back in.

---

## Wayland session

**Wayland is not supported or tested.** The HUD relies on X11 utilities (`wmctrl`, `xdotool`, `xprop`), window-manager behaviour verified on KDE Plasma X11, and X11 `libX11` for the built-in `Win+Alt+M` shortcut. Under Wayland, window control, always-on-top stacking or global toggling may fail. Log in to an **X11/Xorg session** from your display manager's session menu. XWayland has not been validated and is not claimed to work.

---

## HUD opens but shows "Spotify is not connected" / "MPRIS CONNECTION FAILED"

- Start the Spotify desktop client and log in. The HUD attempts to start `spotify` automatically when it is missing **and the HUD is shown**. The hidden login helper does not launch Spotify until you press `Win+Alt+M` for the first time.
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

- The HUD is frameless and uses `Qt.Tool`, "always on top" **while visible**, and X11 helpers to stay above other windows and on all virtual desktops. These tricks are sensitive to the window manager and are only tested on **KDE Plasma 5.27 (X11)**.
- Press **`Win+Alt+M`** or run `~/.local/bin/wubby --toggle` to show/hide it. A hidden HUD is expected: the login helper starts hidden and waits for the shortcut.
- If you use multiple monitors or changed desktop layouts, the HUD may appear on another screen or virtual desktop. Check other desktops.
- Make sure the helper is not stuck: check `pgrep -af 'wubby.*--daemon'` and `tail -n 50 ~/.cache/wubby.log`; if needed log out and back in, then launch again.
- While hidden, Wubby pauses its Spotify window guard. Showing the HUD again re-enables it; the Spotify button in the HUD reveals the native Spotify window.

---

## Application-menu launcher missing or has no icon

```bash
ls -l ~/.local/share/applications/wubby.desktop
ls -l ~/.local/share/icons/hicolor/scalable/apps/wubby.svg
update-desktop-database ~/.local/share/applications 2>/dev/null || true
```

Log out and back in if your application menu does not refresh immediately. The launcher runs `~/.local/bin/wubby --toggle`. Re-run `./installer/linux/install.sh` if the files are missing (omit `--no-desktop`).

---

## Autostart helper not starting at login

The installer writes `~/.config/autostart/wubby.desktop` unless `--no-autostart` was used. Check it exists and points at the installed binary:

```bash
ls -l ~/.config/autostart/wubby.desktop
cat ~/.config/autostart/wubby.desktop
```

The `Exec=` line should be `"/home/<you>/.local/bin/wubby" --daemon --hidden`. Normally the installer also starts that helper immediately in an X11 session, so `Win+Alt+M` works without logging out. If your desktop ignores XDG autostart entries, add `~/.local/bin/wubby --daemon --hidden` to your desktop's own startup applications, or run `~/.local/bin/wubby --start-helper` from a startup script after the X11 session is ready. Run `./installer/linux/install.sh` again (without `--no-autostart`) to restore the entry.

---

## `wubby: command not found`

The installer places the binary in `~/.local/bin`, which is not always on `PATH`. Use the full path:

```bash
~/.local/bin/wubby --toggle
```

Or add `~/.local/bin` to `PATH` in your shell configuration yourself. The desktop launcher, autostart entry and built-in shortcut do not depend on your interactive shell's `PATH`.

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

The illustrated, field-by-field guide with generated setup mockups is in [Spotify Developer setup](spotify-developer-setup.md). Key fixes:

### Spotify says the Redirect URI is invalid

Register this exact Redirect URI in your personal app's settings:

```text
http://127.0.0.1:8888/callback
```

Check for `https`, `localhost`, a trailing slash or a different port. Save the dashboard change before retrying. If you created the app before adding the URI, open the app's **Settings**, add it under **Redirect URIs** (click **Add** if shown) and click **Save**.

### Authorization succeeds in the browser but the HUD doesn't connect

- Ensure port `8888` is free. The HUD falls back to a random loopback port if `8888` is busy, but Spotify requires the exact registered Redirect URI, so the exchange will fail. Find the listener with `ss -ltnp 'sport = :8888'` (or `lsof -i :8888`) and stop that service, then retry.
- Confirm you are running the current release and your browser redirected to `http://127.0.0.1:8888/callback` and showed "Spotify connected".
- Run `~/.local/bin/wubby --auth` in a terminal to see clearer status messages.

### "That doesn't look like a valid Spotify Client ID"

Copy only the Client ID from your app's settings/overview page, not the Client Secret or surrounding text. Client IDs are normally 32 alphanumeric characters. Do not paste the Client Secret — Wubby never needs it.

### App is limited to allowlisted users / friends cannot connect

New Spotify Developer apps typically start in **Development Mode**. Open the app's **User Management** section in the dashboard and add your own Spotify account's name and email if prompted. Extended access is controlled by Spotify and is not guaranteed.

### "Spotify permissions are missing — reconnect your account"

Reconnect so Spotify grants the scopes the app requests:

```bash
~/.local/bin/wubby --auth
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
~/.local/bin/wubby --disconnect
```

If the HUD's background helper is running, this sends a local socket command and clears tokens; otherwise it clears `auth.json` directly. If the HUD was launched in the foreground, stop it and restart so its in-memory state is cleared. To remove all preferences and tokens at once, quit the HUD and run the uninstaller with `--purge`.

---

## Uninstall questions

- The default uninstaller keeps `~/.config/wubby` (preferences and tokens). Use `--purge` to remove it after confirmation.
- The uninstaller removes `~/.config/autostart/wubby.desktop`, the desktop launcher, icon, application and runtime cache files. If a hidden helper or HUD process is still running, the uninstaller warns but does **not** kill it. Log out and back in, or stop the process manually; until then the already-running process remains in memory (and may keep its shortcut grab until it exits). It exits when the X session ends.
- Backup copies `~/.local/bin/wubby.bak.*` are intentionally preserved and listed by the uninstaller. Remove them yourself when you no longer need them.
- A stale socket/log may be removed by the uninstaller; they are recreated on demand if you reinstall.

---

## Privacy reminders when asking for help

Please do not attach or paste:

- `~/.config/wubby/auth.json` (contains OAuth tokens and your Client ID)
- `~/.config/wubby/state.json` (personal listening state)
- Your **Client Secret** (Wubby never uses it)
- Screenshots showing your Client ID, account name or private playlist names

Safe details to include: your distribution and desktop environment, X11 or Wayland, app version/release, exact error messages (without tokens), and relevant terminal output after removing personal information.
