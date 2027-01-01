# Optional: connect your own Spotify Developer app

Spotify Developer credentials are **optional**. Without them, Wubby still provides its core experience through MPRIS: playback controls, track/artist/album information, album artwork and theming, seek, volume, shuffle, repeat, lyrics from LRCLIB, and the visualizer.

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

> **About the guide images:** The images in this guide are **original illustrative mockups generated for Wubby**, not screenshots of Spotify's live dashboard. They show the fields to look for and the values Wubby needs. Spotify's labels, layout and exact wording can change; use the written field instructions as the source of truth.

---

## Before you start

- Have your **Spotify account** ready — use the same account you use in the Spotify desktop app.
- Have a **web browser** on the same computer as Wubby.
- Make sure port **`8888`** is free on `127.0.0.1` (Wubby's loopback redirect listener uses it while authorizing).
- You do **not** need a Client Secret. **Never** paste a Client Secret into Wubby or share one; Wubby does not use or ask for one.
- No payment or credit card is required to create a personal Spotify Developer app.

### At a glance

| Step | Where | What you do |
| --- | --- | --- |
| 1 | Spotify Developer Dashboard | Log in, accept terms if prompted, click **Create app** |
| 2 | Create app form | Enter name/description, leave Website blank, enter the exact Redirect URI, select **Web API**, accept terms, save |
| 3 | App overview | Copy the **Client ID** — never the Client Secret |
| 4 | App settings | Confirm or add the Redirect URI and click **Save** |
| 5 | Wubby | Open **Connect Spotify…** (or run `wubby --auth`), paste the Client ID, click **Connect** |
| 6 | Browser | Log in if asked, approve permissions, return to Wubby |

---

## Step 1 — Open the Spotify Developer Dashboard

1. Open <https://developer.spotify.com/dashboard> in your browser.
2. Log in with your Spotify account.
3. If Spotify shows a developer terms prompt, read and accept it to continue.
4. Click **Create app** (older versions of the dashboard may say **Create an app**).

![Illustrative mockup: Dashboard with the Create app button highlighted, plus instructions to log in with your Spotify account](../assets/guides/spotify-01-dashboard.png)

*Illustrative mockup — open `developer.spotify.com/dashboard`, log in, and click **Create app**.*

---

## Step 2 — Fill in the Create app form

The dashboard may put these fields on a page or in a dialog, and labels can change slightly. Fill them like this:

| Field | What to enter | Why |
| --- | --- | --- |
| **App name** | `Wubby Personal` (or any private name you like) | Just for your own dashboard. Avoid using “Spotify” in the name. |
| **App description** | `Personal controller HUD for my own playback` (or any short description) | Private description for your reference. |
| **Website** (optional) | Leave **blank** | Wubby does not need a website. |
| **Redirect URI** | `http://127.0.0.1:8888/callback` | Wubby's local OAuth callback. It must match **exactly**. |
| **Which API/SDKs are you planning to use?** | Select **Web API** only | Wubby uses the Spotify Web API. Uncheck or leave unchecked Android, iOS, Web Playback SDK, etc. |
| **Developer Terms / Branding Guidelines** checkbox | Check/accept if shown | Required by Spotify to create an app. |
| **Save / Create** button | Click it | Creates the app. |

### Redirect URI rules

Enter this value exactly:

```text
http://127.0.0.1:8888/callback
```

| Must be | Not |
| --- | --- |
| `http` | `https` |
| `127.0.0.1` | `localhost` |
| Port `:8888` | a different port |
| Path `/callback` | another path |
| No trailing slash | `.../callback/` |
| Lowercase host/path as shown | extra spaces or hidden characters |

If the creation form does not include a **Redirect URI** field, or asks you to add URIs after creating the app, continue to [Step 4](#step-4--configure-the-redirect-uri). You can also paste the URI into the field and click **Add** if the form uses an add-button style control.

If Spotify asks "What are you building?" or similar and offers no exact match, choose the closest **Web API / desktop** option; only selecting **Web API** where checkboxes are shown matters for Wubby.

![Illustrative mockup: Create app form with App name, description, blank Website, exact Redirect URI and Web API selected](../assets/guides/spotify-02-create-app.png)

*Illustrative mockup — the important values are the exact Redirect URI and selecting **Web API**.*

---

## Step 3 — Copy the Client ID (and ignore the Client Secret)

After saving, Spotify opens your app's overview page.

1. Find the **Client ID** field. It is normally a **32-character** string of letters and numbers.
2. Click **Copy** next to **Client ID** (or select the whole value and copy it).
3. Keep it for Step 5. You can also paste it into Wubby's `Client ID` field later.
4. **Ignore the Client Secret.** Wubby never asks for it. Do not copy it into Wubby, a terminal, a script, a screenshot, an issue or chat.

> The example value shown in the mockup (`a1b2c3d4e5f60718293a4b5c6d7e8f90`) is only a placeholder. Your real Client ID will be different. A Client ID is an identifier, not a password — but treat your OAuth tokens and `auth.json` as private.

### If you see "Development Mode" / user limits

New Spotify Developer apps commonly start in **Development Mode**, which limits who can use the app. If the dashboard prompts you:

1. Open the app's **User Management** (or equivalent) section.
2. Choose **Add user**.
3. Enter the **name** and **email address** of your own Spotify account (the account you use in the Spotify desktop app).
4. Save and retry authorization.

Spotify can change Development Mode rules and eligibility at any time; follow the instructions shown in your dashboard.

![Illustrative mockup: App overview with Client ID copy button highlighted and Client Secret marked do not copy](../assets/guides/spotify-03-client-id.png)

*Illustrative mockup — copy the **Client ID**; never copy or share the **Client Secret**.*

---

## Step 4 — Configure the Redirect URI

1. In your app's overview, open **Settings** (sometimes labelled **Edit settings**).
2. Find **Redirect URIs**.
3. Make sure this exact URI is listed:

   ```text
   http://127.0.0.1:8888/callback
   ```

4. If it is not listed, paste it into the Redirect URIs field and click **Add** if the dashboard has an Add button.
5. Click **Save** at the bottom/top of settings. Changes do **not** take effect until you save.
6. Optional: confirm the app is still in Development Mode or check **User Management** as described in Step 3 if you expect only your own account to use it.

![Illustrative mockup: Settings page with the exact Redirect URI added and the Save button highlighted](../assets/guides/spotify-04-settings-redirect.png)

*Illustrative mockup — the Redirect URI must match exactly, then click **Save**.*

### Keep port 8888 free while authorizing

The HUD binds a loopback-only listener on `127.0.0.1:8888` to receive the authorization code. If the port is busy, the app falls back to an ephemeral port, but Spotify will reject the authorization because it does not match the Redirect URI registered in your dashboard. Close whatever is using port `8888` and try again.

Check from a terminal if needed:

```bash
ss -ltnp 'sport = :8888'
# or
lsof -i :8888
```

---

## Step 5 — Enter the Client ID in Wubby

Choose one of these methods:

- **From the HUD:** Click the top source pill (it shows **Playing from Spotify** in basic mode) and choose **Connect Spotify…**. Paste the Client ID into the **Client ID** field and click **Connect**.
- **From a terminal:**

  ```bash
  ~/.local/bin/wubby --auth
  ```

  Paste the Client ID when prompted.
- **Environment variable (optional):** Set `WUBBY_CLIENT_ID` before launching the HUD or running `--auth` to pre-fill the field:

  ```bash
  WUBBY_CLIENT_ID="your_client_id_here" ~/.local/bin/wubby --auth
  ```

  Do not save your Client ID into files or scripts that you publish.

### What the Client ID field accepts

- Paste only the **Client ID** from Step 3 — not the Client Secret, not the app name, not extra spaces or surrounding text.
- The dialog accepts 8–128 letters, numbers, `_` or `-` (Spotify Client IDs are normally 32 letters/numbers). If it says *"That doesn't look like a valid Spotify Client ID"*, you probably pasted the Client Secret, an incomplete value or extra text.
- The **Connect** button opens your browser for the authorization step.

![Illustrative mockup: Wubby Connect Spotify dialog with an example Client ID pasted and Connect highlighted](../assets/guides/spotify-05-wubby-client-id.png)

*Illustrative mockup of Wubby's Connect Spotify dialog — paste your Client ID, never the Client Secret.*

Do not put your Client ID into scripts or files that you publish, and do not include it in screenshots or issue reports.

---

## Step 6 — Approve access in your browser

After you click **Connect** (or start `--auth`):

1. Wubby starts a temporary local callback listener on `127.0.0.1:8888` and opens the Spotify authorization page in your browser.
   - If the browser does not open, the dialog/terminal shows the authorization URL so you can open it yourself.
2. Log in to Spotify if asked. Make sure the page names the app you created in Step 2 (for example, `Wubby Personal`).
3. Review the requested permissions and approve/agree. Wubby requests access to:

   - read your private and collaborative playlists;
   - read your profile;
   - read your playback state;
   - read and modify your library (Liked Songs);
   - modify your private and public playlists (the HUD creates new playlists as private);
   - modify your playback state (Connect device transfer).

   Spotify's exact consent wording may differ from the summary above.
4. Approve the request. Spotify redirects your browser to `http://127.0.0.1:8888/callback`, where the local listener receives the authorization code. The browser tab shows **Spotify connected** when it succeeds.
5. The HUD exchanges the code (with a PKCE verifier) for tokens, then loads your profile, playlists and playback context. You can close the browser tab and return to Wubby.

![Illustrative mockup: Browser permission approval screen and Spotify connected callback confirmation](../assets/guides/spotify-06-authorize.png)

*Illustrative mockup — approve access in the browser; the callback tab confirms **Spotify connected**.*

### Security properties of the flow

- OAuth 2.0 **Authorization Code with PKCE** (`S256`), with a random verifier and an OAuth `state` value that is verified on callback.
- No Client Secret is used.
- The callback HTTP server listens on `127.0.0.1` only and is stopped when the flow ends.
- Tokens are stored locally in `~/.config/wubby/auth.json` with mode `0600` inside a `0700` directory, and are refreshed automatically when they expire.
- Nothing is logged with tokens or secrets.

---

## Step 7 — Check connected mode

After connecting, return to Wubby and check that the connection is active:

- The **top pill** now lists your **Liked Songs** and playlists; clicking one opens it in Spotify.
- The **playback source** label becomes specific (for example, a playlist name or Liked Songs) instead of the generic *Playing from Spotify*.
- The **heart button** and **Track Actions** menu can like/unlike the current track and add it to an existing or new playlist.
- The **device button** lists Spotify Connect devices (availability depends on account/Premium and Spotify policies).
- You can run `wubby --auth` again later to reauthorize or grant newly requested permissions; to remove local tokens use `wubby --disconnect`.

- **Basic mode (no Client ID):** The HUD uses MPRIS through `playerctl`. Playback controls, metadata, artwork and the visual interface all work. The source menu shows **Connect Spotify…** instead of playlists, and Web API actions prompt you to connect.
- **Connected mode:** Web API features are available; if an action reports missing permissions, reconnect once so Spotify can grant the newer scope.

Some Spotify Web API playback features (such as transferring playback) require Spotify Premium or may be unavailable for your account or app. The HUD reports Spotify's error rather than pretending the action succeeded.

---

## Disconnecting and removing access

To remove locally stored tokens and disconnect the HUD:

```bash
~/.local/bin/wubby --disconnect
```

If the HUD's background helper is running, it is notified and clears its in-memory session; otherwise the token file is cleared directly. To also remove HUD preferences, use the uninstaller with `--purge` (see [Installation](installation.md)).

To remove the application's access from your Spotify account, manage connected apps in your Spotify account settings on Spotify's website. You may also delete your personal app in the Spotify Developer Dashboard.

---

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| `redirect_uri: Invalid redirect URI` or similar error on Spotify's page | The app's Redirect URI must be exactly `http://127.0.0.1:8888/callback`. Fix it in the dashboard, click **Save**, and try again. |
| Authorization page loads, then fails after approving | Something else is using port `8888`, or the redirect URI differs. Stop the other service and retry. |
| "That doesn't look like a valid Spotify Client ID" | You pasted the Client Secret, an incomplete ID or extra characters. Copy only the Client ID from Step 3. |
| Browser shows an invalid-client / not-found error | Check that the app still exists in your dashboard and that you copied the full Client ID from the correct app. |
| "Spotify permissions are missing — reconnect your account" | Approve the requested scopes again with `wubby --auth` or **Reconnect** in the account dialog. |
| "This action needs Spotify Premium" | Spotify refused the playback action for your account; the HUD cannot override that. |
| "Spotify authorization timed out" | The browser flow was not completed within five minutes. Run it again. |
| Browser does not open | Use the URL printed in the terminal (`--auth`) or the authorization URL shown in the dialog, and open it manually. |
| App is restricted to allowlisted users / friends cannot use it | A personal app in Development Mode is expected to be limited. Add your own Spotify account under **User Management** if prompted; extended access is controlled by Spotify. |
| Connected, but playlists are empty | Check your internet connection, open the source pill to refresh, and confirm the app has the requested playlist scopes. Very new or changed Spotify Web API behaviour may require a newer Wubby release. |

More help: [Troubleshooting](troubleshooting.md).

---

## Field reference (quick copy)

| Value | Exact text |
| --- | --- |
| Dashboard | <https://developer.spotify.com/dashboard> |
| App name | `Wubby Personal` (any private name) |
| App description | `Personal controller HUD for my own playback` (any short description) |
| Website | Leave blank |
| Redirect URI | `http://127.0.0.1:8888/callback` |
| API/SDK | **Web API** |
| Client ID | Copy from your app's overview — normally 32 letters/numbers |
| Client Secret | **Do not use** — Wubby never asks for it |
| Connect from Wubby | Top pill → **Connect Spotify…**, or `~/.local/bin/wubby --auth` |
| Disconnect locally | `~/.local/bin/wubby --disconnect` |

The setup mockups are original Wubby project assets; see [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).
