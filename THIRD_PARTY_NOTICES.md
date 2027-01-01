# Third-party notices

Wubby is licensed under **GPL-3.0-or-later** (see `LICENSE`). It is a single-file Python/PyQt5 application that invokes separately installed system tools and optional online services. **No third-party source code, binaries, fonts or standalone assets are bundled in this repository or its source release archive**; the components below are installed and licensed separately by the user or their distribution. The documentation contains original generated setup mockups and one authentic desktop screenshot with incidental third-party content; see [Screenshots and guide visuals](#screenshots-and-guide-visuals).

## Runtime dependencies

| Component | Role | License | Bundled? |
| --- | --- | --- | --- |
| Python 3 and standard library | Runtime interpreter | Python Software Foundation License 2.0 | No |
| PyQt5 | Qt bindings for Python (QtCore, QtGui, QtNetwork, QtWidgets) | GPL-3.0 (or commercial license from Riverbank Computing) | No |
| Qt 5 | GUI, networking and event-loop toolkit used through PyQt5 | LGPL-3.0 / GPL-3.0 (or commercial) | No |
| libX11 | X11 client library loaded dynamically via Python `ctypes` for the built-in `Win+Alt+M` global shortcut | MIT/X11-style (X.Org) | No |
| Spotify desktop client for Linux | Playback source and MPRIS provider | Proprietary; © Spotify AB and licensors | No |
| playerctl | MPRIS command-line control and metadata tool | LGPL-3.0-or-later | No |
| wmctrl | X11 window manager control | GPL-2.0-or-later | No |
| xdotool | X11 automation utility | BSD-3-Clause | No |
| xprop (x11-utils) | X11 window property query tool | MIT/X11-style (X.Org) | No |
| pgrep (procps-ng) | Process lookup utility | GPL-2.0-or-later / LGPL-2.1-or-later (varies by component; see upstream) | No |

## Optional dependencies

| Component | Role | License | Bundled? |
| --- | --- | --- | --- |
| cava | Audio-reactive visualizer (optional; fallback activity bars are used without it) | MIT | No |
| Ubuntu Sans | Optional typeface requested by the UI | Ubuntu Font Licence 1.0 | No |

## Online services

| Service | Use | Notes |
| --- | --- | --- |
| Spotify Web API and Spotify Accounts | Optional OAuth 2.0 Authorization Code + PKCE sign-in, playlists, Liked Songs, playback context and Connect devices | Governed by Spotify's applicable terms and developer policies. No service code is bundled. |
| LRCLIB (`https://lrclib.net`) | Optional lyrics lookup (title, artist, album, duration) | Governed by LRCLIB's own terms. No service code is bundled. |
| Album artwork URLs reported via MPRIS | Album art display | Fetched by the app from the URL/local file Spotify provides. |

## Screenshots and guide visuals

- `assets/screenshots/wubby-desktop.png` is an authentic screenshot of Wubby running on Linux. Third-party elements visible incidentally in the screenshot (including album artwork and portions of the GitHub interface) remain the property of their respective owners and are not licensed under this project's GPL-3.0-or-later license. The screenshot is included only to document the application.
- `assets/guides/spotify-01-dashboard.png` through `assets/guides/spotify-06-authorize.png` are **original illustrative mockups generated for Wubby**, not screenshots of Spotify's live dashboard or Spotify-provided assets. They are project documentation assets licensed with the project under GPL-3.0-or-later. They use the nominative text “Spotify for Developers” and generic green accents to illustrate the setup fields; no Spotify logo is included. Spotify's actual dashboard layout, labels and policies belong to Spotify AB and can change.

## License compatibility notes

- The application imports **PyQt5**, which is distributed under GPL-3.0 (or a commercial license). Distributing the combined application under **GPL-3.0-or-later** keeps the project compatible with PyQt5's GPL terms and with the GPL-2.0-or-later/ LGPL-2.1-or-later/ LGPL-3.0-or-later tools that are invoked as separate processes.
- External tools are run as separate executables through `subprocess` or `QProcess`; they are not linked into the application and are not distributed here.
- If you redistribute a bundled package that includes any of these third-party components (for example a PyQt5 wheel or Qt libraries), you are responsible for complying with their respective licenses and providing required notices and source/relinking rights. This repository only distributes the project's own source and documentation.
- License texts for system packages are typically installed under `/usr/share/doc/<package>/copyright` (Debian/Ubuntu) or the equivalent location on your distribution.

## Trademarks and independence

**Spotify** is a trademark of Spotify AB. This project is an independent community project and is **not affiliated with, endorsed by, or sponsored by Spotify AB**. The name is used only to describe interoperability with the Spotify desktop client. The Wubby icon and generated guide mockups are original project assets and do not include the Spotify logo; the guide mockups use nominative text only to describe dashboard steps. Third-party album artwork and GitHub interface elements incidentally visible in the desktop screenshot remain the property of their respective owners. Other product and company names are trademarks of their respective owners.
