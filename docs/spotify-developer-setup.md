# Optional: connect your own Spotify Developer app

Spotify Developer credentials are **optional**. Without them, Spotify Cyber HUD still provides its core experience through MPRIS: playback controls, track/artist/album information, album artwork and theming, seek, volume, shuffle, repeat, lyrics from LRCLIB, and the visualizer.

Connecting your own free Spotify Developer application adds Web API features:

| Feature | Without credentials (MPRIS only) | With your own Client ID + authorization |
| --- | --- | --- |
| Play / pause, previous / next | Yes | Yes |
| Track, artist, album, artwork, album-art theme | Yes | Yes |
| Seek, volume, mute, shuffle, repeat | Yes | Yes |
| Lyrics (LRCLIB, internet required) | Yes | Yes |
| Visualizer (optional cava) | Yes | Yes |
| Real playlist browsing and switching | No | Yes |
| Playback source label (playlist / Liked Songs) | Generic ("Playing from Spotify") | Yes |
| Like / unlike current track | No | Yes |
| Add track to an existing or new playlist | No | Yes |
| Spotify Connect device list and transfer | No | Yes (availability depends on account/Premium and Spotify policies) |

> **Important:** Each user creates and uses their **own** Spotify Developer application and is responsible for complying with Spotify's applicable developer terms and policies. This guide does not describe a way around Spotify's restrictions, and the project does not guarantee that an app will be eligible for unrestricted public access or that every feature will be available to every account. Spotify's dashboard, policies and API endpoints can change over time.

## What you need

- A Spotify account (the one you use in the Spotify desktop app).
- A web browser on the same computer as the HUD.
- Port **`8888`** free on `127.0.0.1` (the HUD's loopback redirect listener uses it).
- No Client Secret. **Never** paste a Client Secret into the HUD or share one; this application does not use or ask for one.

## Step 1 — Open the Spotify Developer Dashboard

Go to [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) and log in with your Spotify account. Accept the developer terms if prompted.

## Step 2 — Create a personal application

1. Click **Create app** (or **Create an app**).
2. Enter a name and description of your choice, for example `My Cyber HUD`.
3. If the form asks which API/SDK you plan to use, choose **Web API**.
4. If the form asks for a **Redirect URI**, enter exactly:

   ```text
   http://127.0.0.1:8888/callback
   ```

   (You can also add it after creating the app — see Step 4.)
5. Save the app.

## Step 3 — Find and copy the Client ID

Open the app you created, then open its settings (often labelled **Settings** or **Edit settings**). Copy the **Client ID** — a short alphanumeric identifier. The **Client Secret** is shown nearby; you do **not** need it. Leave it unused and never share it.

## Step 4 — Configure the Redirect URI

In the app settings, under **Redirect URIs**, add exactly:

```text
http://127.0.0.1:8888/callback
```

Save the changes. The address must match exactly — `http` (not `https`), host `127.0.0.1` (not `localhost`), port `8888`, path `/callback`, no trailing slash.

Make sure nothing else is listening on port `8888` while authorizing. The HUD binds a loopback-only listener on `127.0.0.1:8888` to receive the authorization code. If the port is busy, the app falls back to an ephemeral port, but Spotify will reject the authorization because it does not match the Redirect URI registered in your dashboard. Close whatever is using port `8888` and try again.

## Step 5 — Enter the Client ID in the HUD

Choose one of these methods:

- **From the HUD:** Click the top source pill and choose **Connect Spotify…**. Paste the Client ID into the **Client ID** field and click **Connect**.
- **From a terminal:**

  ```bash
  ~/.local/bin/spotify-cyber-hud --auth
  ```

  Paste the Client ID when prompted.
- **Environment variable (optional):** Set `SPOTIFY_CYBER_HUD_CLIENT_ID` before launching the HUD or running `--auth` to pre-fill the field.

Do not put your Client ID into scripts or files that you publish, and do not include it in screenshots or issue reports.

## Step 6 — Connect your Spotify account

After you click **Connect** (or start `--auth`):

1. The HUD starts a temporary local callback listener on `127.0.0.1:8888` and opens the Spotify authorization page in your browser. If the browser does not open, the dialog/terminal shows the authorization URL so you can open it yourself.
2. Log in to Spotify and review the requested permissions. The app requests access to:

   - read your private and collaborative playlists;
   - read your profile;
   - read your playback state;
   - read and modify your library (Liked Songs);
   - modify your private and public playlists (the HUD creates new playlists as private);
   - modify your playback state (Connect device transfer).

3. Approve the request. Spotify redirects your browser to `http://127.0.0.1:8888/callback`, where the local listener receives the authorization code. The browser tab shows "Spotify connected" when it succeeds.
4. The HUD exchanges the code (with a PKCE verifier) for tokens, then loads your profile, playlists and playback context. The browser tab can now be closed.

Security properties of the flow:

- OAuth 2.0 **Authorization Code with PKCE** (`S256`), with a random verifier and an OAuth `state` value that is verified on callback.
- No Client Secret is used.
- The callback HTTP server listens on `127.0.0.1` only and is stopped when the flow ends.
- Tokens are stored locally in `~/.config/spotify-cyber-hud/auth.json` with mode `0600` inside a `0700` directory, and are refreshed automatically when they expire.

> **Development Mode / account limits:** Spotify's developer dashboard may restrict a personal app in Development Mode to a limited set of Spotify accounts and may require you to add your own account in the app's user management settings. Follow the current instructions shown in your dashboard. The project cannot guarantee eligibility for extended access or public use.

## Step 7 — Understand basic vs. connected mode

- **Basic mode (no Client ID):** The HUD uses MPRIS through `playerctl`. Playback controls, metadata, artwork and the visual interface all work. The source menu shows **Connect Spotify…** instead of playlists, and Web API actions prompt you to connect.
- **Connected mode:** The top pill lists your Liked Songs and playlists; clicking one opens it in Spotify. The heart button and Track Actions menu update Liked Songs and playlists. The device button lists Connect devices.
- If an action reports missing permissions, reconnect once so Spotify can grant the newer scope. You can re-run `~/.local/bin/spotify-cyber-hud --auth` to authorize again.
- Some Spotify Web API playback features (such as transferring playback) require Spotify Premium or may be unavailable for your account or app. The HUD reports Spotify's error rather than pretending the action succeeded.

## Disconnecting and removing access

To remove locally stored tokens and disconnect the HUD:

```bash
~/.local/bin/spotify-cyber-hud --disconnect
```

If the HUD's background helper is running, it is notified and clears its in-memory session; otherwise the token file is cleared directly. To also remove HUD preferences, use the uninstaller with `--purge` (see [Installation](installation.md)).

To remove the application's access from your Spotify account, manage connected apps in your Spotify account settings on Spotify's website. You may also delete your personal app in the Spotify Developer Dashboard.

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| `redirect_uri: Invalid redirect URI` or similar error on Spotify's page | The app's Redirect URI must be exactly `http://127.0.0.1:8888/callback`. Fix it in the dashboard, save, and try again. |
| Authorization page loads, then fails after approving | Something else is using port `8888`, or the redirect URI differs. Stop the other service and retry. |
| "That doesn't look like a valid Spotify Client ID" | You pasted the Client Secret or extra characters. Copy only the Client ID. |
| "Spotify permissions are missing — reconnect your account" | Approve the requested scopes again with `spotify-cyber-hud --auth`. |
| "This action needs Spotify Premium" | Spotify refused the playback action for your account; the HUD cannot override that. |
| "Spotify authorization timed out" | The browser flow was not completed within five minutes. Run it again. |
| Browser does not open | Use the URL printed in the terminal (`--auth`) or the authorization URL shown in the dialog, and open it manually. |

More help: [Troubleshooting](troubleshooting.md).
