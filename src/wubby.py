#!/usr/bin/env python3
"""Wubby — smoked-glass Spotify controller for Linux desktops.

All playback control, metadata and album art continue to use MPRIS through
playerctl (the original behaviour).  A built-in X11 global shortcut
(Win+Alt+M, via libX11/ctypes) toggles the HUD; a hidden helper started at
login or by --start-helper keeps the shortcut available.  Optional Spotify
Web API integration (OAuth 2.0 Authorization Code + PKCE, no client secret)
adds real playlist browsing, truthful playback-source labels and Liked
Songs.  Credentials are stored locally in ~/.config/wubby/auth.json with
owner-only permissions and are never logged.
"""

import base64
import colorsys
import ctypes
import ctypes.util
import hashlib
import json
import math
import os
import re
import secrets
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from PyQt5.QtCore import (
    QElapsedTimer, QEvent, QObject, QPointF, QProcess, QRect, QRectF,
    QSize, QSocketNotifier, Qt, QTimer, QUrl, pyqtSignal,
)
from PyQt5.QtGui import (
    QBrush, QColor, QDesktopServices, QFont, QFontMetrics, QImage,
    QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen,
    QPixmap, QPolygonF, QRadialGradient, QTextOption, QTransform,
)
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PyQt5.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QToolTip, QVBoxLayout, QWidget,
)

SOCKET = str(Path.home() / ".cache/wubby.sock")
TITLE = "Wubby"

CONFIG_DIR = Path.home() / ".config/wubby"
AUTH_FILE = CONFIG_DIR / "auth.json"
STATE_FILE = CONFIG_DIR / "state.json"

API_BASE = "https://api.spotify.com/v1"
TOKEN_URL = "https://accounts.spotify.com/api/token"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
DASHBOARD_URL = "https://developer.spotify.com/dashboard"
REDIRECT_PORT = 8888
REDIRECT_PATH = "/callback"
CLIENT_ID_ENV = "WUBBY_CLIENT_ID"

# Built-in X11 global show/hide shortcut: Win (Super/Meta) + Alt + M.
HOTKEY_LABEL = "Win+Alt+M"
HOTKEY_KEY = "m"

# Scopes used by the optional Web API features:
#   playlist-read-private / playlist-read-collaborative -> real playlist list
#   user-read-private                                   -> account id / profile
#   user-read-playback-state                            -> playback context + Connect list
#   user-library-read / user-library-modify             -> like (heart) button
#   playlist-modify-private / playlist-modify-public    -> add tracks / create playlists
#   user-modify-playback-state                          -> transfer Connect playback
SCOPE_LIKE = ("user-library-read", "user-library-modify")
SCOPE_PLAYLIST_EDIT = ("playlist-modify-private", "playlist-modify-public")
SCOPE_DEVICE_TRANSFER = ("user-read-playback-state", "user-modify-playback-state")
SCOPE_LABELS = {
    "playlist-read-private": "browse private playlists",
    "playlist-read-collaborative": "browse collaborative playlists",
    "user-read-private": "read your profile",
    "user-read-playback-state": "read playback and Connect devices",
    "user-library-read": "read Liked Songs",
    "user-library-modify": "add/remove Liked Songs",
    "playlist-modify-private": "edit private playlists",
    "playlist-modify-public": "edit public playlists",
    "user-modify-playback-state": "switch Connect devices",
}
SCOPES = " ".join([
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-read-private",
    "user-read-playback-state",
    "user-library-read",
    "user-library-modify",
    "playlist-modify-private",
    "playlist-modify-public",
    "user-modify-playback-state",
])

LRCLIB_BASE = "https://lrclib.net"
LRCLIB_UA = "wubby/3.0 (Linux desktop HUD)"

FONT_FAMILY = "Ubuntu Sans"

# Panel-local design coordinates (780 x 326 silhouette inside an 836 x 382 window)
PANEL_W, PANEL_H = 780, 326
PANEL_X, PANEL_Y = 28, 24
WINDOW_W, WINDOW_H = PANEL_W + PANEL_X * 2, PANEL_H + 56
# Optional layouts extend the same glass panel downward without moving the top.
LYRICS_EXTRA_H = 128
LYRICS_PANEL_H = PANEL_H + LYRICS_EXTRA_H
EXPANDED_EXTRA_H = 268
EXPANDED_PANEL_H = PANEL_H + EXPANDED_EXTRA_H


# ---------------------------------------------------------------------------
# Process / window helpers (preserved from the original implementation)
# ---------------------------------------------------------------------------
def run(args):
    return subprocess.run(
        args, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True
    )


def mpris_ready():
    return run(["playerctl", "-p", "spotify", "status"]).returncode == 0


def spotify_running():
    return run(["pgrep", "-x", "spotify"]).returncode == 0


def spotify_windows():
    """Every managed native Spotify window id (newest wmctrl order)."""
    result = run(["wmctrl", "-lx"])
    windows = []
    for line in result.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) >= 3 and fields[2].lower().startswith("spotify."):
            windows.append(fields[0])
    return windows


def spotify_window():
    windows = spotify_windows()
    return windows[0] if windows else None


def _wm_state(wid):
    return run(["xprop", "-id", wid, "_NET_WM_STATE"]).stdout


def hide_spotify():
    """Keep the native Spotify window out of sight (minimized, no taskbar).

    Returns True when a visible/unminimized Spotify window was hidden.
    """
    hid_any = False
    for wid in spotify_windows():
        state = _wm_state(wid)
        if "SKIP_TASKBAR" not in state or "SKIP_PAGER" not in state:
            run(["wmctrl", "-i", "-r", wid,
                 "-b", "add,skip_taskbar,skip_pager"])
        if "_NET_WM_STATE_HIDDEN" not in state:
            run(["xdotool", "windowminimize", wid])
            hid_any = True
    return hid_any


def show_spotify():
    """Explicitly reveal the native Spotify window (Open Spotify action)."""
    windows = spotify_windows()
    if windows:
        for wid in windows:
            run(["wmctrl", "-i", "-r", wid,
                 "-b", "remove,skip_taskbar,skip_pager"])
            run(["wmctrl", "-ia", wid])
    else:
        subprocess.Popen(
            ["spotify"], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True
        )


# ---------------------------------------------------------------------------
# Spotify Web API: OAuth 2.0 Authorization Code + PKCE (no client secret)
# ---------------------------------------------------------------------------
class SpotifyError(Exception):
    pass


class SpotifyAuthError(SpotifyError):
    pass


class SpotifyAPIError(SpotifyError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _friendly_http_error(status, raw):
    msg = ""
    try:
        obj = json.loads(raw.decode("utf-8"))
        err = obj.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or "")
    except Exception:
        obj = None
    low = msg.lower()
    if status == 403:
        if "scope" in low or "permission" in low or "not permitted" in low:
            return "Spotify permissions are missing — reconnect your account"
        if "premium" in low:
            return "This action needs Spotify Premium"
        return "Spotify refused the request (HTTP 403)"
    if status == 404:
        return "Spotify item not found"
    if status == 429:
        return "Spotify rate limit reached — try again shortly"
    if status == 401:
        return "Spotify authorization expired — reconnect your account"
    return "Spotify request failed (HTTP %d)" % status


def http_request(method, url, headers=None, data=None, timeout=12):
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", "wubby/2.0")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode() or 200
            body = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return status, body, resp_headers
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        except Exception:
            body = b""
        resp_headers = {}
        try:
            resp_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        except Exception:
            pass
        return exc.code, body, resp_headers
    except (urllib.error.URLError, OSError, TimeoutError):
        raise SpotifyError("Network unavailable — check your connection")


class SpotifyAuth:
    """Secure local credential storage (0600 file in a 0700 directory)."""

    def __init__(self, path=AUTH_FILE):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.client_id = ""
        self.access_token = ""
        self.refresh_token = ""
        self.expires_at = 0.0
        self.scope = ""
        self.user = None
        self.liked_playlist_id = ""
        self.load()

    def load(self):
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return
            if not isinstance(raw, dict):
                return
            self.client_id = str(raw.get("client_id") or "")
            self.access_token = str(raw.get("access_token") or "")
            self.refresh_token = str(raw.get("refresh_token") or "")
            try:
                self.expires_at = float(raw.get("expires_at") or 0.0)
            except (TypeError, ValueError):
                self.expires_at = 0.0
            self.scope = str(raw.get("scope") or "")
            user = raw.get("user")
            self.user = user if isinstance(user, dict) else None
            self.liked_playlist_id = str(raw.get("liked_playlist_id") or "")
            try:
                os.chmod(str(self.path), 0o600)
            except OSError:
                pass

    def save(self):
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(str(self.path.parent), 0o700)
            except OSError:
                pass
            data = {
                "client_id": self.client_id,
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "expires_at": self.expires_at,
                "scope": self.scope,
                "user": self.user,
                "liked_playlist_id": self.liked_playlist_id,
            }
            tmp = self.path.with_name(self.path.name + ".tmp")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, indent=2)
                os.chmod(str(tmp), 0o600)
                os.replace(str(tmp), str(self.path))
            except Exception:
                try:
                    os.unlink(str(tmp))
                except OSError:
                    pass
                raise

    def is_connected(self):
        with self._lock:
            return bool(self.client_id) and bool(self.refresh_token or self.access_token)

    def granted_scopes(self):
        with self._lock:
            return set(str(self.scope or "").split())

    def has_scope(self, scope):
        return scope in self.granted_scopes()

    def missing_scopes(self, required):
        if isinstance(required, str):
            required = required.split()
        granted = self.granted_scopes()
        return [s for s in (required or []) if s not in granted]

    def set_tokens(self, client_id, access_token, refresh_token, expires_at, scope):
        with self._lock:
            self.client_id = client_id
            self.access_token = access_token
            self.refresh_token = refresh_token or ""
            self.expires_at = float(expires_at)
            self.scope = scope or ""
            self.save()

    def set_user(self, user):
        with self._lock:
            if isinstance(user, dict):
                self.user = {
                    "id": str(user.get("id") or ""),
                    "display_name": str(user.get("display_name") or ""),
                    "product": str(user.get("product") or ""),
                }
            self.save()

    def set_liked_playlist_id(self, playlist_id):
        with self._lock:
            if playlist_id and playlist_id != self.liked_playlist_id:
                self.liked_playlist_id = playlist_id
                self.save()

    def disconnect(self):
        with self._lock:
            self.access_token = ""
            self.refresh_token = ""
            self.expires_at = 0.0
            self.scope = ""
            self.user = None
            self.liked_playlist_id = ""
            self.save()

    def access_token_valid(self):
        with self._lock:
            if self.access_token and time.time() < self.expires_at - 60:
                return self.access_token
        return self.refresh()

    def refresh(self):
        with self._lock:
            if self.access_token and time.time() < self.expires_at - 60:
                return self.access_token
            if not self.refresh_token or not self.client_id:
                raise SpotifyAuthError("Not connected to Spotify")
            data = urllib.parse.urlencode({
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
                "client_id": self.client_id,
            }).encode("utf-8")
            status, raw, _ = http_request(
                "POST", TOKEN_URL,
                {"Content-Type": "application/x-www-form-urlencoded"}, data,
            )
            if status != 200:
                raise SpotifyAuthError("Spotify authorization expired — reconnect your account")
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise SpotifyAuthError("Spotify returned an invalid token response")
            token = obj.get("access_token")
            if not token:
                raise SpotifyAuthError("Spotify did not return an access token")
            self.access_token = str(token)
            if obj.get("refresh_token"):
                self.refresh_token = str(obj["refresh_token"])
            if obj.get("scope"):
                self.scope = str(obj["scope"])
            try:
                expires_in = float(obj.get("expires_in") or 3600)
            except (TypeError, ValueError):
                expires_in = 3600.0
            self.expires_at = time.time() + expires_in
            self.save()
            return self.access_token


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        srv = self.server.owner  # type: ignore[attr-defined]
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != srv.callback_path:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        query = urllib.parse.parse_qs(parsed.query)
        srv.code = (query.get("code") or [None])[0]
        srv.state = (query.get("state") or [None])[0]
        srv.error = (query.get("error") or [None])[0]
        srv.event.set()
        ok = bool(srv.code) and not srv.error
        title = "Spotify connected" if ok else "Spotify authorization failed"
        msg = ("You can close this tab and return to the HUD."
               if ok else "Return to the HUD and try again.")
        body = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            "<title>%s</title><style>"
            "body{background:#0d0e11;color:#e9e9ec;font-family:sans-serif;"
            "display:flex;align-items:center;justify-content:center;height:100vh;margin:0}"
            "h1{font-weight:600;font-size:22px}p{color:#a9a9b1}</style></head>"
            "<body><div><h1>%s</h1><p>%s</p></div></body></html>"
            % (title, title, msg)
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


class OAuthCallbackServer:
    """Loopback-only redirect listener (127.0.0.1, never exposed)."""

    def __init__(self, preferred_port=REDIRECT_PORT, callback_path=REDIRECT_PATH):
        self.callback_path = callback_path
        self.event = threading.Event()
        self.code = None
        self.state = None
        self.error = None
        try:
            self.httpd = HTTPServer(("127.0.0.1", preferred_port), _CallbackHandler)
        except OSError:
            self.httpd = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        self.httpd.owner = self  # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.15},
            daemon=True,
        )

    def start(self):
        self._thread.start()

    def wait(self, timeout, cancel_event=None):
        deadline = time.time() + timeout
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return False
            remaining = deadline - time.time()
            if remaining <= 0:
                return False
            if self.event.wait(min(0.15, remaining)):
                return True

    def stop(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass


def spotify_pkce_login(client_id, open_browser=True, on_url=None,
                       on_status=None, timeout=300, cancel_event=None):
    """Run the Authorization Code + PKCE flow.  Returns a token dict."""
    client_id = (client_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", client_id):
        raise SpotifyAuthError("That doesn't look like a valid Spotify Client ID")
    srv = OAuthCallbackServer(REDIRECT_PORT, REDIRECT_PATH)
    redirect_uri = "http://127.0.0.1:%d%s" % (srv.port, REDIRECT_PATH)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    }
    auth_url = AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)
    srv.start()
    try:
        if on_url:
            on_url(auth_url, redirect_uri)
        if on_status:
            on_status("Waiting for authorization in your browser…")
        if open_browser:
            try:
                webbrowser.open(auth_url)
            except Exception:
                pass
        if not srv.wait(timeout, cancel_event):
            if cancel_event is not None and cancel_event.is_set():
                raise SpotifyAuthError("Authorization cancelled")
            raise SpotifyAuthError("Authorization timed out — try again")
        if cancel_event is not None and cancel_event.is_set():
            raise SpotifyAuthError("Authorization cancelled")
        if srv.error:
            raise SpotifyAuthError("Spotify authorization was denied (%s)" % srv.error)
        if not srv.code:
            raise SpotifyAuthError("Spotify did not return an authorization code")
        if srv.state != state:
            raise SpotifyAuthError("Authorization state check failed")
        data = urllib.parse.urlencode({
            "grant_type": "authorization_code",
            "code": srv.code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        }).encode("utf-8")
        status, raw, _ = http_request(
            "POST", TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded"}, data,
        )
        if status != 200:
            raise SpotifyAuthError("Token exchange failed (HTTP %d)" % status)
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise SpotifyAuthError("Spotify returned an invalid token response")
        if not obj.get("access_token"):
            raise SpotifyAuthError("Spotify did not return an access token")
        try:
            expires_in = float(obj.get("expires_in") or 3600)
        except (TypeError, ValueError):
            expires_in = 3600.0
        return {
            "client_id": client_id,
            "access_token": str(obj["access_token"]),
            "refresh_token": str(obj.get("refresh_token") or ""),
            "expires_at": time.time() + expires_in,
            "scope": str(obj.get("scope") or SCOPES),
        }
    finally:
        srv.stop()


class SpotifyClient:
    """Thin Spotify Web API client (runs network calls off the UI thread)."""

    def __init__(self, auth):
        self.auth = auth
        self._name_cache = {}
        self._lock = threading.Lock()

    def is_connected(self):
        return self.auth.is_connected()

    def authorize(self, client_id, open_browser=True, on_url=None,
                  on_status=None, cancel_event=None):
        tokens = spotify_pkce_login(
            client_id, open_browser=open_browser,
            on_url=on_url, on_status=on_status,
            cancel_event=cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            raise SpotifyAuthError("Authorization cancelled")
        self.auth.set_tokens(
            tokens["client_id"], tokens["access_token"],
            tokens["refresh_token"], tokens["expires_at"], tokens["scope"],
        )
        me = self.api("GET", "/me")
        if not isinstance(me, dict) or not me.get("id"):
            raise SpotifyAPIError(500, "Could not read Spotify profile")
        self.auth.set_user(me)
        return self.auth.user

    def api(self, method, path, params=None, body=None, _retry=0):
        token = self.auth.access_token_valid()
        url = API_BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": "Bearer " + token}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif method in ("PUT", "POST", "DELETE"):
            data = b""
        status, raw, resp_headers = http_request(method, url, headers, data)
        if status == 401 and _retry == 0:
            try:
                self.auth.refresh()
            except SpotifyAuthError:
                raise
            return self.api(method, path, params, body, 1)
        if status == 429 and _retry == 0:
            try:
                wait = float(resp_headers.get("retry-after", "1"))
            except (TypeError, ValueError):
                wait = 1.0
            time.sleep(min(3.0, max(0.3, wait)))
            return self.api(method, path, params, body, 1)
        if 200 <= status < 300:
            if not raw:
                return None
            try:
                return json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return None
        raise SpotifyAPIError(status, _friendly_http_error(status, raw))

    def fetch_playlists(self):
        """Return (playlists, liked_uri).  Liked Songs is first when present."""
        me = self.auth.user or {}
        user_id = str(me.get("id") or "")
        items = []
        offset = 0
        limit = 50
        while offset < 400:
            page = self.api("GET", "/me/playlists", {"limit": limit, "offset": offset})
            if not isinstance(page, dict):
                break
            batch = page.get("items") or []
            for raw in batch:
                if not isinstance(raw, dict) or not raw.get("id"):
                    continue
                owner = raw.get("owner") or {}
                items.append({
                    "id": str(raw.get("id")),
                    "name": str(raw.get("name") or "Untitled playlist"),
                    "uri": str(raw.get("uri") or ("spotify:playlist:" + str(raw.get("id")))),
                    "owner_id": str(owner.get("id") or ""),
                    "collaborative": bool(raw.get("collaborative")),
                    "public": raw.get("public"),
                })
            if len(batch) < limit or not page.get("next"):
                break
            offset += limit
        playlists = []
        liked_uri = None
        for item in items:
            is_real_liked = (
                user_id and item["owner_id"] == user_id
                and item["name"].strip().lower() == "liked songs"
            )
            if is_real_liked and liked_uri is None:
                liked_uri = item["uri"]
                liked_id = item["id"]
                self.auth.set_liked_playlist_id(liked_id)
                continue
            playlists.append(item)
        if liked_uri is None and user_id:
            liked_uri = "spotify:user:%s:collection" % user_id
        return playlists, liked_uri

    def fetch_playback(self):
        return self.api("GET", "/me/player", {"additional_types": "track"})

    def fetch_playlist_name(self, playlist_id):
        key = "pl:" + playlist_id
        with self._lock:
            if key in self._name_cache:
                return self._name_cache[key]
        data = self.api("GET", "/playlists/%s" % urllib.parse.quote(playlist_id),
                        {"fields": "id,name,owner,uri"})
        name = str((data or {}).get("name") or "")
        owner = ((data or {}).get("owner") or {}).get("id") or ""
        with self._lock:
            self._name_cache[key] = (name, str(owner))
        return name, str(owner)

    def cached_playlist_name(self, playlist_id):
        with self._lock:
            return self._name_cache.get("pl:" + playlist_id)

    def track_is_liked(self, track_id):
        if not track_id:
            raise SpotifyAPIError(400, "No music track selected")
        # February 2026 Web API: the old /me/tracks/contains route was removed
        # for personal/dev apps; use the URI-based library endpoint.
        data = self.api(
            "GET", "/me/library/contains",
            {"uris": "spotify:track:" + str(track_id)},
        )
        return bool(data and isinstance(data, list) and data[0])

    def set_track_liked(self, track_id, liked):
        if not track_id:
            raise SpotifyAPIError(400, "No music track selected")
        method = "PUT" if liked else "DELETE"
        # February 2026 Web API: save/remove library items with URIs.
        self.api(method, "/me/library", {"uris": "spotify:track:" + str(track_id)})

    def create_playlist(self, user_id, name):
        name = (name or "").strip()
        if not name:
            raise SpotifyAPIError(400, "Playlist name cannot be empty")
        # February 2026 Web API: create under the authenticated user without
        # a user-id path; the caller's profile id is still used for ownership.
        data = self.api(
            "POST", "/me/playlists",
            body={"name": name, "public": False, "description": ""},
        )
        if not isinstance(data, dict) or not data.get("id"):
            raise SpotifyAPIError(500, "Spotify did not confirm the new playlist")
        pid = str(data["id"])
        owner = data.get("owner") if isinstance(data.get("owner"), dict) else {}
        return {
            "id": pid,
            "name": str(data.get("name") or name),
            "uri": str(data.get("uri") or ("spotify:playlist:" + pid)),
            "owner_id": str(owner.get("id") or user_id or ""),
            "collaborative": bool(data.get("collaborative", False)),
            "public": bool(data.get("public", False)),
        }

    def add_track_to_playlist(self, playlist_id, track_id):
        if not playlist_id:
            raise SpotifyAPIError(400, "No playlist selected")
        if not track_id:
            raise SpotifyAPIError(400, "No music track selected")
        # February 2026 Web API: playlist items are managed via /items.
        # Spotify confirms this operation with a 2xx response; anything else
        # raises SpotifyAPIError so the HUD never reports a false success.
        result = self.api(
            "POST", "/playlists/%s/items" % urllib.parse.quote(playlist_id),
            body={"uris": ["spotify:track:" + str(track_id)]},
        )
        return result if isinstance(result, dict) else {}

    def fetch_devices(self):
        data = self.api("GET", "/me/player/devices")
        raw = data.get("devices") if isinstance(data, dict) else data
        devices = []
        for item in raw or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            devices.append({
                "id": str(item.get("id")),
                "name": str(item.get("name") or "Unknown device"),
                "type": str(item.get("type") or "Device"),
                "is_active": bool(item.get("is_active")),
                "is_restricted": bool(item.get("is_restricted")),
                "is_private_session": bool(item.get("is_private_session")),
                "volume_percent": item.get("volume_percent"),
            })
        return devices

    def transfer_playback(self, device_id, play=None):
        if not device_id:
            raise SpotifyAPIError(400, "No device selected")
        body = {"device_ids": [device_id]}
        if play is not None:
            body["play"] = bool(play)
        try:
            return self.api("PUT", "/me/player", body=body)
        except SpotifyAPIError as exc:
            if exc.status == 404:
                raise SpotifyAPIError(
                    404, "Device is unavailable or Spotify has no active session"
                )
            raise


# ---------------------------------------------------------------------------
# Lyrics — LRCLIB public API (no API key; optionally synced LRC lyrics)
# ---------------------------------------------------------------------------
_LRC_STAMP_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(text):
    """Parse an LRC document into a sorted list of (seconds, line) tuples."""
    timed = []
    for raw in (text or "").splitlines():
        pos = 0
        stamps = []
        while True:
            match = _LRC_STAMP_RE.match(raw, pos)
            if not match:
                break
            minutes = int(match.group(1))
            seconds = int(match.group(2))
            frac_raw = match.group(3) or ""
            if len(frac_raw) == 3:
                frac = int(frac_raw) / 1000.0
            elif len(frac_raw) == 2:
                frac = int(frac_raw) / 100.0
            elif len(frac_raw) == 1:
                frac = int(frac_raw) / 10.0
            else:
                frac = 0.0
            stamps.append(minutes * 60 + seconds + frac)
            pos = match.end()
        line = raw[pos:].strip()
        if not stamps or not line:
            continue
        for stamp in stamps:
            timed.append((stamp, line))
    timed.sort(key=lambda item: item[0])
    out = []
    for item in timed:
        if not out or item != out[-1]:
            out.append(item)
    return out


def _norm_lyrics_text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def _lrclib_request(path, params):
    url = LRCLIB_BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        status, raw, headers = http_request(
            "GET", url,
            {"User-Agent": LRCLIB_UA, "Accept": "application/json"},
            timeout=8,
        )
    except SpotifyError as exc:
        return 0, None, {}, str(exc)
    if status == 200:
        try:
            return status, json.loads(raw.decode("utf-8")), headers, ""
        except (ValueError, UnicodeDecodeError):
            return status, None, headers, "Lyrics service returned invalid data"
    return status, None, headers, ""


def _lyrics_result_from_record(record):
    if not isinstance(record, dict):
        return None
    if record.get("instrumental"):
        return {
            "status": "instrumental", "lines": [], "plain_lines": [],
            "message": "Instrumental track — no lyrics", "source": "LRCLIB",
            "id": record.get("id"),
        }
    synced = parse_lrc(record.get("syncedLyrics") or "")
    if synced:
        return {
            "status": "synced", "lines": synced,
            "plain_lines": [ln.strip() for ln in (record.get("plainLyrics") or "").splitlines() if ln.strip()],
            "message": "", "source": "LRCLIB", "id": record.get("id"),
        }
    plain_raw = record.get("plainLyrics") or ""
    plain = [ln.strip() for ln in plain_raw.splitlines() if ln.strip()]
    if plain:
        return {
            "status": "plain", "lines": [], "plain_lines": plain,
            "message": "", "source": "LRCLIB", "id": record.get("id"),
        }
    return None


def _pick_search_result(records, title, artist, album, duration):
    norm_title = _norm_lyrics_text(title)
    norm_artist = _norm_lyrics_text(artist)
    norm_album = _norm_lyrics_text(album)
    artist_tokens = {t for t in norm_artist.split() if len(t) > 1}
    scored = []
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        rec_title = _norm_lyrics_text(rec.get("trackName") or rec.get("name"))
        rec_artist = _norm_lyrics_text(rec.get("artistName") or "")
        if not rec_title or not rec_artist:
            continue
        title_ok = (rec_title == norm_title or rec_title in norm_title
                    or norm_title in rec_title)
        rec_tokens = {t for t in rec_artist.split() if len(t) > 1}
        artist_ok = (rec_artist == norm_artist or rec_artist in norm_artist
                     or norm_artist in rec_artist
                     or (artist_tokens and rec_tokens
                         and bool(artist_tokens & rec_tokens)))
        if not (title_ok and artist_ok):
            continue
        rec_dur = rec.get("duration")
        try:
            rec_dur = float(rec_dur)
        except (TypeError, ValueError):
            rec_dur = None
        if duration is not None and rec_dur is not None:
            diff = abs(rec_dur - duration)
            if diff > max(5.0, duration * 0.04):
                continue
        elif duration is not None:
            diff = 99.0
        else:
            diff = 0.0
        score = diff
        if rec_title != norm_title:
            score += 1.5
        if rec_artist != norm_artist:
            score += 0.8
        if norm_album and _norm_lyrics_text(rec.get("albumName") or "") == norm_album:
            score -= 0.4
        scored.append((score, rec))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0])
    return scored[0][1]


def fetch_lyrics(title, artist, album="", duration_s=None):
    """Fetch lyrics from LRCLIB.  Never raises; returns an honest status dict."""
    title = (title or "").strip()
    artist = (artist or "").strip()
    album = (album or "").strip()
    if not title or not artist:
        return {
            "status": "unavailable", "lines": [], "plain_lines": [],
            "message": "Lyrics are unavailable for this item.", "source": "",
        }
    duration = None
    try:
        if duration_s is not None:
            val = float(duration_s)
            if 1.0 <= val <= 3600.0:
                duration = int(round(val))
    except (TypeError, ValueError):
        duration = None
    params = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    if duration is not None:
        params["duration"] = duration
    status, data, headers, err = _lrclib_request("/api/get", params)
    if err:
        return {"status": "error", "lines": [], "plain_lines": [],
                "message": err, "source": "LRCLIB"}
    if status == 200:
        result = _lyrics_result_from_record(data)
        if result:
            return result
        status = 404
    if status in (429, 503):
        retry = str(headers.get("retry-after") or "").strip()
        if retry:
            msg = "Lyrics service is busy — try again in about %s seconds." % retry
        else:
            msg = "Lyrics service is busy — try again shortly."
        return {"status": "error", "lines": [], "plain_lines": [],
                "message": msg, "source": "LRCLIB"}
    if status not in (0, 404):
        return {"status": "error", "lines": [], "plain_lines": [],
                "message": "Lyrics service unavailable (HTTP %d)." % status,
                "source": "LRCLIB"}
    if status == 404:
        # Exact signature was not found: make one respectful keyword lookup
        # and only accept a candidate whose title/artist/duration really match.
        time.sleep(0.25)
        s_params = {"track_name": title, "artist_name": artist}
        s_status, s_data, s_headers, s_err = _lrclib_request("/api/search", s_params)
        if s_err:
            return {"status": "error", "lines": [], "plain_lines": [],
                    "message": s_err, "source": "LRCLIB"}
        if s_status in (429, 503):
            retry = str(s_headers.get("retry-after") or "").strip()
            msg = ("Lyrics service is busy — try again in about %s seconds." % retry
                   if retry else "Lyrics service is busy — try again shortly.")
            return {"status": "error", "lines": [], "plain_lines": [],
                    "message": msg, "source": "LRCLIB"}
        if s_status == 200 and isinstance(s_data, list):
            rec = _pick_search_result(s_data, title, artist, album, duration)
            if rec:
                result = _lyrics_result_from_record(rec)
                if result:
                    return result
        elif s_status not in (200,):
            return {"status": "error", "lines": [], "plain_lines": [],
                    "message": "Lyrics service unavailable (HTTP %d)." % s_status,
                    "source": "LRCLIB"}
    return {"status": "not_found", "lines": [], "plain_lines": [],
            "message": "LRCLIB has no match for this track.", "source": "LRCLIB"}


def cli_auth():
    auth = SpotifyAuth(AUTH_FILE)
    env_id = os.environ.get(CLIENT_ID_ENV, "").strip()
    client_id = env_id or auth.client_id
    print("Wubby — Spotify authorization (OAuth 2.0 PKCE)")
    print("1. Create a free app at %s" % DASHBOARD_URL)
    print("2. Add this Redirect URI in the app settings: http://127.0.0.1:%d%s"
          % (REDIRECT_PORT, REDIRECT_PATH))
    print("3. Paste the app's Client ID below (no client secret is needed).")
    if auth.is_connected() and auth.user:
        print("Currently connected as: %s"
              % (auth.user.get("display_name") or auth.user.get("id")))
    if not client_id:
        try:
            client_id = input("Spotify Client ID: ").strip()
        except EOFError:
            client_id = ""
    if not client_id:
        print("No Client ID provided.")
        return 1
    client = SpotifyClient(auth)

    def on_url(url, redirect):
        print("\nIf your browser does not open automatically, visit:\n%s\n" % url)

    def on_status(msg):
        print(msg, flush=True)

    try:
        me = client.authorize(client_id, open_browser=True,
                              on_url=on_url, on_status=on_status)
        print("Connected to Spotify as %s." % (me.get("display_name") or me.get("id")))
        print("Credentials stored in %s (mode 0600)." % AUTH_FILE)
        return 0
    except SpotifyError as exc:
        print("Authorization failed: %s" % exc)
        return 1


# ---------------------------------------------------------------------------
# Painting helpers — smoked glass panel with raised bevel
# ---------------------------------------------------------------------------
def col(r, g, b, a=255):
    return QColor(int(r), int(g), int(b), int(a))


def make_panel_path(w=PANEL_W, h=PANEL_H, d=0.0):
    """Silhouette: rounded glass slab, raised top plateau, right waist scoop."""
    left = d
    top = d
    base_top = 12.0 + d
    bottom = h - d
    r = max(8.0, 46.0 - d)               # left corners (soft radius)
    rt = max(10.0, 50.0 - d * 0.8)       # top-right corner
    rb = max(12.0, 48.0 - d * 0.6)       # bottom-right corner
    plat_l = 214.0 + d * 0.5
    plat_r = 566.0 - d * 0.5
    trans_l = max(20.0, 54.0 - d * 0.8)
    trans_r = max(18.0, 46.0 - d * 0.8)
    pinch = max(0.0, 12.0 - d * 0.45)
    right_u = w - d - 1.5                # upper right edge
    right_l = w - d - 8.0                # lower right edge after the waist
    path = QPainterPath()
    path.moveTo(plat_l, top)
    path.lineTo(plat_r, top)
    path.cubicTo(plat_r + trans_r * 0.5, top,
                 plat_r + trans_r * 0.48, base_top,
                 plat_r + trans_r, base_top)
    path.lineTo(right_u - rt, base_top)
    path.cubicTo(right_u - rt * 0.45, base_top,
                 right_u, base_top + rt * 0.45,
                 right_u, base_top + rt)
    path.lineTo(right_u, 150.0)
    path.cubicTo(right_u, 168.0, right_u - pinch, 180.0,
                 right_u - pinch, 196.0)
    path.cubicTo(right_u - pinch, 212.0, right_l, 228.0, right_l, 248.0)
    path.lineTo(right_l, bottom - rb)
    path.cubicTo(right_l, bottom - rb * 0.45,
                 right_l - rb * 0.45, bottom,
                 right_l - rb, bottom)
    path.lineTo(left + r, bottom)
    path.cubicTo(left + r * 0.45, bottom,
                 left, bottom - r * 0.45,
                 left, bottom - r)
    path.lineTo(left, base_top + r)
    path.cubicTo(left, base_top + r * 0.45,
                 left + r * 0.45, base_top,
                 left + r, base_top)
    path.lineTo(plat_l - trans_l, base_top)
    path.cubicTo(plat_l - trans_l * 0.5, base_top,
                 plat_l - trans_l * 0.5, top,
                 plat_l, top)
    path.closeSubpath()
    return path


def draw_soft_shadow(painter, path, dx=0.0, dy=0.0, spread=14.0,
                     alpha=120, layers=10):
    """Layered translucent strokes approximate a soft Gaussian drop shadow."""
    painter.save()
    painter.translate(dx, dy)
    painter.setBrush(Qt.NoBrush)
    for i in range(layers, 0, -1):
        t = i / float(layers)
        width = spread * 2.0 * t
        layer_alpha = int(alpha * 2.4 * ((1.0 - t) ** 1.5) / layers) + 1
        pen = QPen(col(0, 0, 0, min(255, layer_alpha)), width)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)
    painter.setPen(Qt.NoPen)
    painter.setBrush(col(0, 0, 0, max(1, alpha // 3)))
    painter.drawPath(path)
    painter.restore()


def mix_color(a, b, t):
    """Linear blend between two QColors (including alpha)."""
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        int(round(a.red() * (1.0 - t) + b.red() * t)),
        int(round(a.green() * (1.0 - t) + b.green() * t)),
        int(round(a.blue() * (1.0 - t) + b.blue() * t)),
        int(round(a.alpha() * (1.0 - t) + b.alpha() * t)),
    )


def with_alpha(color, alpha):
    c = QColor(color)
    c.setAlpha(int(max(0, min(255, alpha))))
    return c


def shade_color(color, factor):
    """Scale RGB brightness while preserving alpha."""
    c = QColor(color)
    return QColor(
        int(max(0, min(255, round(c.red() * factor)))),
        int(max(0, min(255, round(c.green() * factor)))),
        int(max(0, min(255, round(c.blue() * factor)))),
        c.alpha(),
    )


def neutral_palette():
    """Sensible cool-silver fallback when artwork/palette is unavailable."""
    return {
        "primary": QColor(210, 216, 228),
        "secondary": QColor(162, 170, 188),
        "glow": QColor(234, 238, 246),
        "deep": QColor(52, 58, 72),
    }


def make_palette(primary, secondary=None, glow=None, deep=None):
    primary = QColor(primary)
    if secondary is None:
        secondary = mix_color(primary, QColor(20, 22, 30), 0.42)
    else:
        secondary = QColor(secondary)
    if glow is None:
        glow = mix_color(primary, QColor(255, 255, 255), 0.66)
    else:
        glow = QColor(glow)
    if deep is None:
        deep = mix_color(primary, QColor(10, 11, 14), 0.68)
    else:
        deep = QColor(deep)
    return {
        "primary": primary,
        "secondary": QColor(secondary),
        "glow": QColor(glow),
        "deep": QColor(deep),
    }


def copy_palette(palette):
    base = neutral_palette()
    for key in ("primary", "secondary", "glow", "deep"):
        if palette and palette.get(key) is not None:
            base[key] = QColor(palette[key])
    return base


def lerp_palette(a, b, t):
    a = copy_palette(a)
    b = copy_palette(b)
    t = max(0.0, min(1.0, float(t)))
    return {key: mix_color(a[key], b[key], t)
            for key in ("primary", "secondary", "glow", "deep")}


def extract_palette(pixmap):
    """Extract a restrained dominant/secondary accent palette from artwork.

    Uses weighted hue buckets from a tiny scaled copy.  Dark, grey or failed
    extractions fall back to the neutral silver palette instead of guessing.
    """
    if pixmap is None or pixmap.isNull():
        return neutral_palette()
    try:
        img = pixmap.scaled(
            64, 64, Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation,
        ).toImage().convertToFormat(QImage.Format_RGB32)
        w, h = img.width(), img.height()
        buckets = {}
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                c = QColor(img.pixel(x, y))
                if c.alpha() < 32:
                    continue
                v = c.valueF()
                s = c.hsvSaturationF()
                hue = c.hsvHueF()
                if v < 0.10 or hue < 0.0 or s < 0.16:
                    continue
                idx = int(hue * 18.0) % 18
                weight = (0.22 + s) * (0.28 + v * 0.82)
                rec = buckets.setdefault(idx, [0.0, 0.0, 0.0, 0.0])
                rec[0] += weight
                rec[1] += c.redF() * weight
                rec[2] += c.greenF() * weight
                rec[3] += c.blueF() * weight
        if not buckets:
            return neutral_palette()
        ranked = sorted(buckets.items(), key=lambda item: item[1][0],
                        reverse=True)
        if ranked[0][1][0] <= 0.0:
            return neutral_palette()

        def make_accent(rec, sat_floor=0.42, val_floor=0.72):
            wsum = max(1e-6, rec[0])
            r, g, b = rec[1] / wsum, rec[2] / wsum, rec[3] / wsum
            hh, ss, vv = colorsys.rgb_to_hsv(r, g, b)
            # Keep the artwork hue but lift it enough for dark glass contrast.
            s2 = max(sat_floor, min(0.82, ss * 1.10 + 0.06))
            v2 = max(val_floor, min(0.94, vv * 0.92 + 0.30))
            return QColor.fromHsvF(hh, s2, v2)

        primary_bucket, primary_rec = ranked[0]
        primary = make_accent(primary_rec)
        secondary = None
        for bucket, rec in ranked[1:]:
            dist = min((bucket - primary_bucket) % 18,
                       (primary_bucket - bucket) % 18)
            if dist >= 2 and rec[0] >= primary_rec[0] * 0.07:
                secondary = make_accent(rec, sat_floor=0.34, val_floor=0.64)
                break
        if secondary is None:
            hh = primary.hsvHueF()
            ss = primary.hsvSaturationF()
            vv = primary.valueF()
            secondary = QColor.fromHsvF(
                hh, max(0.30, min(0.64, ss * 0.72)),
                max(0.56, min(0.80, vv * 0.80)),
            )
        glow = QColor.fromHsvF(
            primary.hsvHueF(),
            max(0.08, min(0.30, primary.hsvSaturationF() * 0.26)),
            0.97,
        )
        deep = mix_color(primary, QColor(10, 11, 14), 0.68)
        return {
            "primary": primary,
            "secondary": secondary,
            "glow": glow,
            "deep": deep,
        }
    except Exception:
        return neutral_palette()


def blur_artwork(pixmap, size=96):
    """Create a small, soft blurred copy of the artwork for the glass layer."""
    if pixmap is None or pixmap.isNull():
        return None
    try:
        scaled = pixmap.scaled(
            size, size, Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation,
        )
        if scaled.width() > size or scaled.height() > size:
            x = max(0, (scaled.width() - size) // 2)
            y = max(0, (scaled.height() - size) // 2)
            scaled = scaled.copy(x, y, size, size)
        tiny = scaled.scaled(10, 10, Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation)
        return tiny.scaled(size, size, Qt.IgnoreAspectRatio,
                           Qt.SmoothTransformation)
    except Exception:
        return None


def _draw_cover_pixmap(painter, pixmap, width, height):
    if pixmap is None or pixmap.isNull():
        return
    scaled = pixmap.scaled(
        max(1, int(round(width))), max(1, int(round(height))),
        Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation,
    )
    x = (width - scaled.width()) / 2.0
    y = (height - scaled.height()) / 2.0
    painter.drawPixmap(int(round(x)), int(round(y)), scaled)


def render_background(width, height, ox, oy, palette=None, blur_pixmap=None,
                      panel_h=PANEL_H, panel_w=PANEL_W):
    """Render smoked glass, blurred artwork layer and bevel to a cached pixmap.

    The silhouette and raised bevel follow the reference HUD; saturated
    reflections/rims are driven by the artwork palette, over a dark glass base.
    """
    palette = copy_palette(palette or neutral_palette())
    ac = palette["primary"]
    sec = palette["secondary"]
    glow = palette["glow"]
    deep = palette["deep"]

    def A(color, alpha):
        return with_alpha(color, alpha)

    pm = QPixmap(width, height)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    W, H = float(panel_w), float(panel_h)
    outer = make_panel_path(panel_w, panel_h, 0.0)
    inner = make_panel_path(panel_w, panel_h, 7.5)
    ring = outer.subtracted(inner)

    # --- Soft drop shadow into the transparent window margin ---
    p.save()
    p.translate(ox, oy)
    draw_soft_shadow(p, outer, 0.0, 10.0, 20.0, 120, 11)
    draw_soft_shadow(p, outer, 0.0, 4.0, 9.0, 95, 8)
    p.restore()

    # --- Extruded glass thickness lip below the slab ---
    p.save()
    p.translate(ox, oy + 2.4)
    lip = QLinearGradient(0, 0, 0, H)
    lip.setColorAt(0.0, A(mix_color(col(48, 50, 58), ac, 0.20), 206))
    lip.setColorAt(0.45, col(21, 22, 27, 236))
    lip.setColorAt(1.0, col(6, 6, 9, 246))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(lip))
    p.drawPath(outer)
    p.restore()

    # Inner shadow around inner bevel for depth
    p.save()
    p.translate(ox, oy)
    draw_soft_shadow(p, inner, 0.0, 0.0, 9.0, 120, 6)
    p.restore()

    # --- Panel body, clipped to silhouette ---
    p.save()
    p.translate(ox, oy)
    p.setClipPath(outer, Qt.IntersectClip)

    # Faint blurred album artwork underneath the smoked glass
    if blur_pixmap is not None and not blur_pixmap.isNull():
        p.save()
        p.setOpacity(0.66)
        _draw_cover_pixmap(p, blur_pixmap, W, H)
        p.restore()

    # Dark translucent charcoal body over the blur (keeps text contrast high)
    g = QLinearGradient(0, 0, 0, H)
    top_body = mix_color(col(24, 25, 31), ac, 0.10)
    top_body.setAlpha(210)
    mid_body = mix_color(col(15, 16, 20), ac, 0.045)
    mid_body.setAlpha(222)
    low_body = mix_color(col(10, 10, 14), deep, 0.12)
    low_body.setAlpha(230)
    end_body = mix_color(col(12, 11, 15), ac, 0.06)
    end_body.setAlpha(232)
    g.setColorAt(0.00, top_body)
    g.setColorAt(0.12, mid_body)
    g.setColorAt(0.48, mid_body)
    g.setColorAt(0.82, low_body)
    g.setColorAt(1.00, end_body)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawPath(outer)

    # --- Smoked glass inner surface (kept dark; artwork adds atmosphere) ---
    p.save()
    p.setClipPath(inner, Qt.IntersectClip)

    # Cool smoky haze in the top-left corner
    rg = QRadialGradient(QPointF(58, -4), 184)
    rg.setColorAt(0.0, col(206, 210, 222, 118))
    rg.setColorAt(0.30, col(138, 142, 158, 34))
    rg.setColorAt(0.62, col(112, 116, 132, 8))
    rg.setColorAt(1.0, col(120, 122, 140, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(0, 0, W, H))

    # Wispy smoke plume drifting right along the upper-left strip
    p.save()
    p.translate(112, 34)
    p.scale(1.5, 0.55)
    rg = QRadialGradient(QPointF(0, 0), 55)
    rg.setColorAt(0.0, A(glow, 48))
    rg.setColorAt(0.55, A(glow, 18))
    rg.setColorAt(1.0, A(glow, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-110, -110, 220, 220))
    p.restore()
    p.save()
    p.translate(98, 57)
    p.scale(1.25, 0.8)
    rg = QRadialGradient(QPointF(0, 0), 34)
    rg.setColorAt(0.0, col(150, 148, 158, 32))
    rg.setColorAt(1.0, col(130, 128, 140, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-70, -70, 140, 140))
    p.restore()

    # Soft light wash along the upper-left strip beneath the raised bevel
    p.save()
    p.translate(206, 13)
    p.scale(2.2, 0.42)
    rg = QRadialGradient(QPointF(0, 0), 62)
    rg.setColorAt(0.0, col(220, 224, 236, 54))
    rg.setColorAt(0.6, col(170, 174, 190, 18))
    rg.setColorAt(1.0, col(160, 164, 178, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-120, -120, 240, 240))
    p.restore()

    # Album-tinted reflection hugging the left edge
    p.save()
    p.translate(0, 92)
    p.scale(0.55, 0.62)
    rg = QRadialGradient(QPointF(0, 0), 112)
    rg.setColorAt(0.0, A(mix_color(sec, glow, 0.30), 122))
    rg.setColorAt(0.5, A(sec, 38))
    rg.setColorAt(1.0, A(sec, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-100, -200, 200, 400))
    p.restore()
    p.save()
    p.translate(20, 246)
    p.scale(1.2, 0.8)
    rg = QRadialGradient(QPointF(0, 0), 92)
    rg.setColorAt(0.0, A(sec, 22))
    rg.setColorAt(1.0, A(sec, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-120, -120, 240, 240))
    p.restore()

    # Gentle ambient lift across the lower half (soft reflected light)
    g = QLinearGradient(0, H * 0.55, 0, H)
    g.setColorAt(0.0, col(120, 124, 138, 0))
    g.setColorAt(0.72, col(120, 124, 138, 4))
    g.setColorAt(1.0, col(120, 124, 138, 8))
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(0, H * 0.55, W, H * 0.45))
    p.save()
    p.translate(540, H - 20)
    p.scale(1.9, 0.5)
    rg = QRadialGradient(QPointF(0, 0), 130)
    rg.setColorAt(0.0, col(144, 144, 156, 22))
    rg.setColorAt(1.0, col(144, 144, 156, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-200, -200, 400, 400))
    p.restore()

    rg = QRadialGradient(QPointF(330, 10), 210)
    rg.setColorAt(0.0, A(glow, 12))
    rg.setColorAt(1.0, A(glow, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(0, 0, W, H))

    # Restrained diagonal album-accent reflection across the right half
    p.save()
    p.translate(692, 132)
    p.rotate(45.0)
    band = QLinearGradient(-42, 0, 42, 0)
    band.setColorAt(0.0, A(ac, 0))
    band.setColorAt(0.5, A(ac, 14))
    band.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(band))
    p.drawRect(QRectF(-42, -230, 84, 460))
    p.restore()

    # Localized album-tinted light near the right waist / corners
    p.save()
    p.translate(W, 194)
    p.scale(0.85, 1.0)
    rg = QRadialGradient(QPointF(0, 0), 130)
    rg.setColorAt(0.0, A(ac, 86))
    rg.setColorAt(0.38, A(ac, 44))
    rg.setColorAt(0.72, A(ac, 14))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-220, -220, 440, 440))
    p.restore()

    rg = QRadialGradient(QPointF(W - 78, H), 105)
    rg.setColorAt(0.0, A(ac, 16))
    rg.setColorAt(0.55, A(ac, 7))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(0, 0, W, H))

    rg = QRadialGradient(QPointF(618, 0), 100)
    rg.setColorAt(0.0, A(mix_color(ac, glow, 0.35), 14))
    rg.setColorAt(0.6, A(ac, 6))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(0, 0, W, H))

    # Warm accent bleed rising from the bottom edge near the right corner
    p.save()
    p.translate(672, H + 4)
    p.scale(1.42, 0.55)
    rg = QRadialGradient(QPointF(0, 0), 78)
    rg.setColorAt(0.0, A(ac, 92))
    rg.setColorAt(0.45, A(ac, 64))
    rg.setColorAt(0.62, A(ac, 44))
    rg.setColorAt(0.76, A(ac, 22))
    rg.setColorAt(0.9, A(ac, 6))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-90, -160, 180, 320))
    p.restore()

    # Top sheen + inner shadow below the top bevel
    g = QLinearGradient(0, 8, 0, 42)
    g.setColorAt(0.0, col(255, 255, 255, 16))
    g.setColorAt(0.45, col(255, 255, 255, 6))
    g.setColorAt(1.0, col(255, 255, 255, 0))
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(6, 8, W - 12, 36))

    g = QLinearGradient(0, 8, 0, 28)
    g.setColorAt(0.0, col(0, 0, 0, 92))
    g.setColorAt(1.0, col(0, 0, 0, 0))
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(6, 8, W - 12, 22))

    # Soft reflection just above bottom bevel
    g = QLinearGradient(0, H - 30, 0, H - 8)
    g.setColorAt(0.0, col(255, 255, 255, 0))
    g.setColorAt(1.0, col(255, 255, 255, 8))
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(6, H - 30, W - 12, 22))
    p.restore()  # end inner body clip

    # --- Outer bevel band (silver on the left, album accent on the right) ---
    p.save()
    p.setClipPath(ring, Qt.IntersectClip)
    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0.00, A(mix_color(col(212, 216, 228), glow, 0.25), 86))
    g.setColorAt(0.10, col(136, 140, 152, 42))
    g.setColorAt(0.30, col(74, 76, 86, 12))
    g.setColorAt(0.55, col(0, 0, 0, 0))
    g.setColorAt(0.70, A(sec, 24))
    g.setColorAt(0.86, A(ac, 58))
    g.setColorAt(1.00, A(mix_color(ac, glow, 0.22), 84))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(-2, -2, W + 4, H + 4))

    p.save()
    p.translate(W - 14, 196)
    p.scale(0.55, 1.0)
    rg = QRadialGradient(QPointF(0, 0), 112)
    rg.setColorAt(0.0, A(mix_color(ac, glow, 0.18), 118))
    rg.setColorAt(0.5, A(ac, 42))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-180, -180, 360, 360))
    p.restore()
    p.save()
    p.translate(W - 72, H - 4)
    p.scale(1.5, 0.5)
    rg = QRadialGradient(QPointF(0, 0), 60)
    rg.setColorAt(0.0, A(mix_color(ac, glow, 0.15), 104))
    rg.setColorAt(0.55, A(ac, 38))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-120, -180, 240, 360))
    p.restore()
    rg = QRadialGradient(QPointF(W - 126, 10), 88)
    rg.setColorAt(0.0, A(mix_color(ac, glow, 0.28), 96))
    rg.setColorAt(0.55, A(ac, 38))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-20, -20, W + 40, H + 40))

    # Localized rim speculars
    p.save()
    p.translate(16, 24)
    rg = QRadialGradient(QPointF(0, 0), 74)
    rg.setColorAt(0.0, col(255, 255, 255, 236))
    rg.setColorAt(0.45, col(240, 244, 255, 96))
    rg.setColorAt(1.0, col(240, 244, 255, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-110, -110, 220, 220))
    p.restore()
    p.save()
    p.translate(2, 106)
    p.scale(0.42, 1.0)
    rg = QRadialGradient(QPointF(0, 0), 60)
    rg.setColorAt(0.0, col(255, 255, 255, 176))
    rg.setColorAt(0.5, col(244, 247, 255, 68))
    rg.setColorAt(1.0, col(244, 247, 255, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-150, -150, 300, 300))
    p.restore()
    p.save()
    p.translate(0, 204)
    p.scale(0.42, 1.0)
    rg = QRadialGradient(QPointF(0, 0), 60)
    rg.setColorAt(0.0, col(255, 255, 255, 205))
    rg.setColorAt(0.5, col(244, 247, 255, 82))
    rg.setColorAt(1.0, col(244, 247, 255, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-150, -150, 300, 300))
    p.restore()
    p.save()
    p.translate(92, H)
    p.scale(1.0, 0.42)
    rg = QRadialGradient(QPointF(0, 0), 52)
    rg.setColorAt(0.0, col(255, 255, 255, 215))
    rg.setColorAt(0.5, col(244, 247, 255, 82))
    rg.setColorAt(1.0, col(244, 247, 255, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-150, -150, 300, 300))
    p.restore()
    p.save()
    p.translate(520, H)
    p.scale(1.0, 0.42)
    rg = QRadialGradient(QPointF(0, 0), 52)
    rg.setColorAt(0.0, col(255, 255, 255, 196))
    rg.setColorAt(0.5, col(244, 247, 255, 70))
    rg.setColorAt(1.0, col(244, 247, 255, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-150, -150, 300, 300))
    p.restore()
    p.save()
    p.translate(206, 10)
    p.scale(1.0, 0.5)
    rg = QRadialGradient(QPointF(0, 0), 62)
    rg.setColorAt(0.0, col(255, 255, 255, 140))
    rg.setColorAt(0.5, col(244, 246, 255, 46))
    rg.setColorAt(1.0, col(244, 246, 255, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-160, -160, 320, 320))
    p.restore()
    p.save()
    p.translate(642, 12)
    p.scale(1.0, 0.5)
    rg = QRadialGradient(QPointF(0, 0), 54)
    rg.setColorAt(0.0, A(mix_color(ac, glow, 0.22), 182))
    rg.setColorAt(0.5, A(ac, 68))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-160, -160, 320, 320))
    p.restore()
    p.save()
    p.translate(766, 198)
    p.scale(0.42, 1.0)
    rg = QRadialGradient(QPointF(0, 0), 84)
    rg.setColorAt(0.0, A(mix_color(ac, glow, 0.16), 226))
    rg.setColorAt(0.5, A(ac, 84))
    rg.setColorAt(1.0, A(ac, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-210, -200, 420, 400))
    p.restore()

    # Bottom accent filament concentrated right-of-center
    bx0 = W * 0.805
    bx1 = W * 0.966

    def _bottom_accent_gradient():
        grad = QLinearGradient(bx0, 0, bx1, 0)
        steps = [
            (0.000, 0), (0.085, 20), (0.170, 68), (0.250, 122),
            (0.380, 174), (0.490, 214), (0.590, 204), (0.680, 130),
            (0.760, 76), (0.850, 56), (0.930, 26), (1.000, 0),
        ]
        for pos, alpha in steps:
            grad.setColorAt(pos, A(mix_color(ac, glow, 0.10), alpha))
        return grad

    p.save()
    p.setClipPath(ring, Qt.IntersectClip)
    p.setOpacity(0.40)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(_bottom_accent_gradient()))
    p.drawRect(QRectF(bx0, H - 26, bx1 - bx0, 40))
    p.restore()
    p.save()
    p.setClipPath(ring, Qt.IntersectClip)
    p.setClipRect(QRectF(bx0, H - 4.5, bx1 - bx0, 12), Qt.IntersectClip)
    p.setOpacity(0.66)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(_bottom_accent_gradient()))
    p.drawRect(QRectF(bx0, H - 4.5, bx1 - bx0, 12))
    p.restore()

    # Cool silver return wrapped around the bottom-right corner arc
    p.save()
    p.translate(W - 25, H - 19)
    rg = QRadialGradient(QPointF(0, 0), 34)
    rg.setColorAt(0.0, col(236, 236, 242, 200))
    rg.setColorAt(0.45, col(204, 206, 216, 96))
    rg.setColorAt(1.0, col(170, 172, 182, 0))
    p.setBrush(QBrush(rg))
    p.drawRect(QRectF(-110, -110, 220, 220))
    p.restore()
    p.restore()  # end ring clip

    # --- Outer specular rim line ---
    rim_path = make_panel_path(panel_w, panel_h, 2.0)
    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0.00, col(255, 255, 255, 228))
    g.setColorAt(0.07, col(242, 244, 252, 175))
    g.setColorAt(0.20, col(190, 194, 206, 118))
    g.setColorAt(0.36, col(132, 136, 150, 68))
    g.setColorAt(0.52, col(120, 120, 132, 54))
    g.setColorAt(0.68, A(mix_color(glow, sec, 0.45), 74))
    g.setColorAt(0.85, A(mix_color(glow, ac, 0.55), 96))
    g.setColorAt(1.00, A(mix_color(glow, ac, 0.35), 110))
    pen = QPen(QBrush(g), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPath(rim_path)

    # --- Inner rim highlight lines ---
    p.save()
    p.setClipPath(inner, Qt.IntersectClip)
    p.setClipRect(QRectF(0, 0, W * 0.78, H), Qt.IntersectClip)
    g = QLinearGradient(0, 0, 0, H)
    g.setColorAt(0.00, col(242, 245, 252, 186))
    g.setColorAt(0.10, col(206, 210, 222, 136))
    g.setColorAt(0.45, col(146, 149, 160, 82))
    g.setColorAt(0.80, col(110, 110, 122, 54))
    g.setColorAt(1.00, A(mix_color(glow, ac, 0.35), 72))
    p.setPen(QPen(QBrush(g), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(inner)
    p.restore()

    p.save()
    p.setClipPath(inner, Qt.IntersectClip)
    p.setClipRect(QRectF(W * 0.70, 0, W * 0.30, H), Qt.IntersectClip)
    g = QLinearGradient(W * 0.70, 0, W, 0)
    g.setColorAt(0.00, A(glow, 0))
    g.setColorAt(0.18, A(mix_color(glow, ac, 0.42), 72))
    g.setColorAt(0.40, A(mix_color(glow, ac, 0.35), 106))
    g.setColorAt(0.70, A(mix_color(glow, ac, 0.25), 98))
    g.setColorAt(1.00, A(mix_color(glow, ac, 0.10), 84))
    p.setPen(QPen(QBrush(g), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(inner)
    p.restore()

    p.save()
    p.setClipPath(inner, Qt.IntersectClip)
    p.setClipRect(QRectF(W - 80, H - 56, 84, 62), Qt.IntersectClip)
    g = QLinearGradient(W - 80, 0, W - 2, 0)
    g.setColorAt(0.00, col(214, 216, 228, 0))
    g.setColorAt(0.35, col(220, 222, 232, 86))
    g.setColorAt(0.58, col(232, 232, 240, 156))
    g.setColorAt(0.78, col(242, 242, 248, 206))
    g.setColorAt(1.00, col(208, 210, 220, 132))
    p.setPen(QPen(QBrush(g), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(inner)
    p.restore()

    p.restore()  # end outer clip
    p.end()
    return pm


# ---------------------------------------------------------------------------
# Custom vector icons (drawn on a 24-unit grid)
# ---------------------------------------------------------------------------
def _heart_path():
    path = QPainterPath()
    path.moveTo(12.0, 20.4)
    path.cubicTo(10.6, 19.3, 3.6, 14.2, 3.6, 8.9)
    path.cubicTo(3.6, 6.0, 5.75, 3.9, 8.4, 3.9)
    path.cubicTo(10.1, 3.9, 11.35, 4.9, 12.0, 6.2)
    path.cubicTo(12.65, 4.9, 13.9, 3.9, 15.6, 3.9)
    path.cubicTo(18.25, 3.9, 20.4, 6.0, 20.4, 8.9)
    path.cubicTo(20.4, 14.2, 13.4, 19.3, 12.0, 20.4)
    path.closeSubpath()
    return path


def paint_icon(painter, kind, cx, cy, size, color, filled=False, bg_color=None):
    """Draw a silver/coral vector icon centred at (cx, cy)."""
    painter.save()
    painter.translate(cx - size / 2.0, cy - size / 2.0)
    painter.scale(size / 24.0, size / 24.0)
    pen = QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

    if kind == "list":
        painter.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap))
        for y in (6.6, 12.0, 17.4):
            painter.drawLine(QPointF(4.6, y), QPointF(4.7, y))
            painter.drawLine(QPointF(8.6, y), QPointF(19.4, y))

    elif kind == "chevron":
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(QPolygonF([
            QPointF(7.4, 9.6), QPointF(12.0, 14.4), QPointF(16.6, 9.6),
        ]))

    elif kind == "heart":
        # Reference heart is a touch wider than tall: compress vertically.
        painter.translate(12.0, 12.0)
        painter.scale(1.0, 0.88)
        painter.translate(-12.0, -12.0)
        path = _heart_path()
        if filled:
            painter.setPen(QPen(color, 1.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(QBrush(color))
            painter.drawPath(path)
        else:
            painter.setPen(QPen(color, 1.85, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)

    elif kind == "note":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        for hx, hy in ((7.8, 17.2), (16.6, 15.1)):
            painter.save()
            painter.translate(hx, hy)
            painter.rotate(-18.0)
            painter.drawEllipse(QPointF(0, 0), 3.15, 2.25)
            painter.restore()
        painter.setPen(QPen(color, 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawLine(QPointF(10.6, 16.9), QPointF(10.6, 5.2))
        painter.drawLine(QPointF(19.4, 14.8), QPointF(19.4, 3.1))
        beam = QPainterPath()
        beam.moveTo(10.0, 5.1)
        beam.lineTo(20.0, 3.0)
        beam.lineTo(20.0, 6.7)
        beam.lineTo(10.0, 8.8)
        beam.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawPath(beam)

    elif kind == "shuffle":
        painter.setPen(QPen(color, 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        top = QPainterPath()
        top.moveTo(3.7, 7.3)
        top.lineTo(7.0, 7.3)
        top.cubicTo(9.2, 7.3, 10.0, 8.3, 10.8, 9.8)
        top.cubicTo(11.5, 11.1, 12.0, 12.9, 12.9, 14.3)
        top.cubicTo(13.8, 15.7, 14.8, 16.7, 17.0, 16.7)
        top.lineTo(20.0, 16.7)
        painter.drawPath(top)
        bottom = QPainterPath()
        bottom.moveTo(3.7, 16.7)
        bottom.lineTo(7.0, 16.7)
        bottom.cubicTo(9.2, 16.7, 10.0, 15.7, 10.8, 14.2)
        bottom.cubicTo(11.5, 12.9, 12.0, 11.1, 12.9, 9.7)
        bottom.cubicTo(13.8, 8.3, 14.8, 7.3, 17.0, 7.3)
        bottom.lineTo(20.0, 7.3)
        painter.drawPath(bottom)
        painter.drawPolyline(QPolygonF([
            QPointF(17.7, 4.8), QPointF(20.3, 7.3), QPointF(17.7, 9.8),
        ]))
        painter.drawPolyline(QPolygonF([
            QPointF(17.7, 14.2), QPointF(20.3, 16.7), QPointF(17.7, 19.2),
        ]))

    elif kind == "repeat":
        painter.setPen(QPen(color, 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        top = QPainterPath()
        top.moveTo(4.4, 12.4)
        top.lineTo(4.4, 11.0)
        top.cubicTo(4.4, 8.9, 6.0, 7.4, 8.1, 7.4)
        top.lineTo(19.4, 7.4)
        painter.drawPath(top)
        painter.drawPolyline(QPolygonF([
            QPointF(17.2, 5.2), QPointF(19.6, 7.4), QPointF(17.2, 9.6),
        ]))
        bottom = QPainterPath()
        bottom.moveTo(19.6, 11.6)
        bottom.lineTo(19.6, 13.0)
        bottom.cubicTo(19.6, 15.1, 18.0, 16.6, 15.9, 16.6)
        bottom.lineTo(4.6, 16.6)
        painter.drawPath(bottom)
        painter.drawPolyline(QPolygonF([
            QPointF(6.8, 14.4), QPointF(4.4, 16.6), QPointF(6.8, 18.8),
        ]))

    elif kind == "retry":
        painter.setPen(QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        arc = QPainterPath()
        arc.moveTo(19.2, 8.6)
        arc.cubicTo(17.6, 5.4, 14.2, 3.7, 10.6, 4.4)
        arc.cubicTo(6.2, 5.3, 3.4, 9.6, 4.3, 13.9)
        arc.cubicTo(5.2, 18.2, 9.4, 20.8, 13.6, 19.7)
        arc.cubicTo(16.4, 19.0, 18.5, 16.9, 19.4, 14.2)
        painter.drawPath(arc)
        painter.drawPolyline(QPolygonF([
            QPointF(19.8, 4.4), QPointF(19.2, 8.9), QPointF(14.8, 8.0),
        ]))

    elif kind == "volume":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        spk = QPainterPath()
        spk.moveTo(3.2, 9.3)
        spk.lineTo(6.8, 9.3)
        spk.lineTo(11.4, 5.0)
        spk.lineTo(11.4, 19.0)
        spk.lineTo(6.8, 14.7)
        spk.lineTo(3.2, 14.7)
        spk.closeSubpath()
        painter.drawPath(spk)
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        w1 = QPainterPath()
        w1.moveTo(14.4, 8.4)
        w1.cubicTo(16.0, 9.7, 16.0, 14.3, 14.4, 15.6)
        painter.drawPath(w1)
        w2 = QPainterPath()
        w2.moveTo(17.2, 5.8)
        w2.cubicTo(20.4, 8.7, 20.4, 15.3, 17.2, 18.2)
        painter.drawPath(w2)

    elif kind == "mute":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        spk = QPainterPath()
        spk.moveTo(3.2, 9.3)
        spk.lineTo(6.8, 9.3)
        spk.lineTo(11.4, 5.0)
        spk.lineTo(11.4, 19.0)
        spk.lineTo(6.8, 14.7)
        spk.lineTo(3.2, 14.7)
        spk.closeSubpath()
        painter.drawPath(spk)
        painter.setPen(QPen(color, 1.9, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(15.0, 9.4), QPointF(20.2, 14.6))
        painter.drawLine(QPointF(20.2, 9.4), QPointF(15.0, 14.6))

    elif kind == "prev":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawRoundedRect(QRectF(5.7, 5.8, 2.1, 12.4), 1.05, 1.05)
        tri = QPainterPath()
        tri.moveTo(18.4, 5.9)
        tri.lineTo(9.4, 12.0)
        tri.lineTo(18.4, 18.1)
        tri.closeSubpath()
        painter.setPen(QPen(color, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QBrush(color))
        painter.drawPath(tri)

    elif kind == "next":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawRoundedRect(QRectF(16.2, 5.8, 2.1, 12.4), 1.05, 1.05)
        tri = QPainterPath()
        tri.moveTo(5.6, 5.9)
        tri.lineTo(14.6, 12.0)
        tri.lineTo(5.6, 18.1)
        tri.closeSubpath()
        painter.setPen(QPen(color, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QBrush(color))
        painter.drawPath(tri)

    elif kind == "play":
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QBrush(color))
        tri = QPainterPath()
        tri.moveTo(8.2, 5.0)
        tri.lineTo(19.3, 12.0)
        tri.lineTo(8.2, 19.0)
        tri.closeSubpath()
        painter.drawPath(tri)

    elif kind == "pause":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawRoundedRect(QRectF(6.9, 4.8, 3.7, 14.4), 1.7, 1.7)
        painter.drawRoundedRect(QRectF(13.4, 4.8, 3.7, 14.4), 1.7, 1.7)

    elif kind == "external":
        painter.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        box = QPainterPath()
        box.moveTo(11.2, 5.0)
        box.lineTo(6.2, 5.0)
        box.cubicTo(5.0, 5.0, 4.2, 5.8, 4.2, 7.0)
        box.lineTo(4.2, 17.8)
        box.cubicTo(4.2, 19.0, 5.0, 19.8, 6.2, 19.8)
        box.lineTo(17.0, 19.8)
        box.cubicTo(18.2, 19.8, 19.0, 19.0, 19.0, 17.8)
        box.lineTo(19.0, 12.8)
        painter.drawPath(box)
        painter.drawLine(QPointF(11.2, 12.8), QPointF(19.8, 4.2))
        painter.drawPolyline(QPolygonF([
            QPointF(14.6, 4.2), QPointF(19.8, 4.2), QPointF(19.8, 9.4),
        ]))

    elif kind == "spotify":
        circle = QPainterPath()
        circle.addEllipse(QPointF(12, 12), 11.2, 11.2)
        stripes = QPainterPath()
        s1 = QPainterPath()
        s1.moveTo(6.1, 9.2)
        s1.cubicTo(9.2, 7.5, 13.3, 7.8, 16.8, 10.0)
        s2 = QPainterPath()
        s2.moveTo(6.7, 12.5)
        s2.cubicTo(9.3, 11.1, 12.6, 11.3, 15.4, 13.0)
        s3 = QPainterPath()
        s3.moveTo(7.4, 15.4)
        s3.cubicTo(9.5, 14.3, 12.0, 14.4, 14.2, 15.7)
        for path, width in ((s1, 2.5), (s2, 2.2), (s3, 1.9)):
            stroker = QPainterPathStroker()
            stroker.setWidth(width)
            stroker.setCapStyle(Qt.RoundCap)
            stroker.setJoinStyle(Qt.RoundJoin)
            stripes.addPath(stroker.createStroke(path))
        logo = circle.subtracted(stripes)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawPath(logo)

    elif kind == "device":
        bg = bg_color or col(22, 23, 27, 255)
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(3.6, 5.0, 13.6, 10.6), 2.4, 2.4)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(QRectF(12.6, 10.8, 8.2, 9.6), 2.6, 2.6)
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(14.2, 12.4, 5.0, 6.4), 1.7, 1.7)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(16.7, 16.5), 0.95, 0.95)

    elif kind == "star":
        # Sparkle is authored in its own centred coordinate space; move it to
        # the centre of the 24-grid so paint_icon's translate/scale centres it.
        painter.translate(12.0, 12.0)
        spark = QPainterPath()
        spark.moveTo(0.0, -6.4)
        spark.quadTo(0.9, -0.9, 6.4, 0.0)
        spark.quadTo(0.9, 0.9, 0.0, 6.4)
        spark.quadTo(-0.9, 0.9, -6.4, 0.0)
        spark.quadTo(-0.9, -0.9, 0.0, -6.4)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawPath(spark)

    elif kind == "more":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        for dx in (5.6, 12.0, 18.4):
            painter.drawEllipse(QPointF(dx, 12.0), 1.7, 1.7)

    elif kind == "lyrics":
        painter.setPen(QPen(color, 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        bubble = QPainterPath()
        bubble.addRoundedRect(QRectF(3.7, 4.4, 16.6, 12.6), 3.2, 3.2)
        tail = QPainterPath()
        tail.moveTo(7.6, 16.9)
        tail.lineTo(5.8, 20.0)
        tail.lineTo(11.2, 16.9)
        painter.drawPath(bubble)
        painter.drawLine(QPointF(7.2, 8.8), QPointF(16.8, 8.8))
        painter.drawLine(QPointF(7.2, 12.6), QPointF(14.2, 12.6))

    elif kind in ("expand", "collapse"):
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        if kind == "expand":
            painter.drawPolyline(QPolygonF([
                QPointF(8.0, 5.0), QPointF(12.0, 9.0), QPointF(16.0, 5.0),
            ]))
            painter.drawPolyline(QPolygonF([
                QPointF(8.0, 12.4), QPointF(12.0, 16.4), QPointF(16.0, 12.4),
            ]))
            painter.drawLine(QPointF(5.0, 19.2), QPointF(19.0, 19.2))
        else:
            painter.drawPolyline(QPolygonF([
                QPointF(8.0, 9.0), QPointF(12.0, 5.0), QPointF(16.0, 9.0),
            ]))
            painter.drawPolyline(QPolygonF([
                QPointF(8.0, 16.4), QPointF(12.0, 12.4), QPointF(16.0, 16.4),
            ]))
            painter.drawLine(QPointF(5.0, 19.2), QPointF(19.0, 19.2))

    elif kind == "plus":
        painter.setPen(QPen(color, 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawLine(QPointF(12.0, 5.2), QPointF(12.0, 18.8))
        painter.drawLine(QPointF(5.2, 12.0), QPointF(18.8, 12.0))

    elif kind == "check":
        painter.setPen(QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(QPolygonF([
            QPointF(5.0, 12.4), QPointF(9.8, 17.0), QPointF(19.0, 7.2),
        ]))

    elif kind in ("back", "chevron_left"):
        painter.setPen(QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(QPolygonF([
            QPointF(14.4, 6.2), QPointF(8.6, 12.0), QPointF(14.4, 17.8),
        ]))

    elif kind == "bars":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        for dx, hh in ((5.0, 6.0), (9.1, 12.5), (13.2, 9.0), (17.3, 14.0)):
            painter.drawRoundedRect(
                QRectF(dx - 1.05, 12.0 - hh / 2.0, 2.1, hh), 1.05, 1.05)

    elif kind == "computer":
        painter.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(3.8, 5.0, 16.4, 10.8), 2.0, 2.0)
        painter.drawLine(QPointF(12.0, 15.8), QPointF(12.0, 19.0))
        painter.drawLine(QPointF(8.0, 19.2), QPointF(16.0, 19.2))

    elif kind == "speaker":
        painter.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(6.4, 3.8, 11.2, 16.4), 2.2, 2.2)
        painter.drawEllipse(QPointF(12.0, 14.0), 3.0, 3.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(12.0, 7.8), 1.0, 1.0)

    elif kind == "phone":
        painter.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(7.2, 3.6, 9.6, 16.8), 2.4, 2.4)
        painter.drawLine(QPointF(10.8, 17.2), QPointF(13.2, 17.2))

    painter.restore()


# ---------------------------------------------------------------------------
# Custom-painted widgets
# ---------------------------------------------------------------------------
class AlbumArt(QWidget):
    """Rounded album artwork with glass bevel frame and soft shadow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(156, 156)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._pixmap = None
        self.accent = QColor(210, 216, 228)
        self._rect = QRectF(8, 8, 140, 140)
        self._path = QPainterPath()
        self._path.addRoundedRect(self._rect, 11, 11)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_image(self, pixmap):
        if pixmap is None or pixmap.isNull():
            self._pixmap = None
            self.update()
            return
        scaled = pixmap.scaled(
            140, 140, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        if scaled.width() > 140 or scaled.height() > 140:
            x = max(0, (scaled.width() - 140) // 2)
            y = max(0, (scaled.height() - 140) // 2)
            scaled = scaled.copy(x, y, 140, 140)
        self._pixmap = scaled
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        draw_soft_shadow(p, self._path, 0.0, 3.5, 7.5, 110, 7)
        r = self._rect
        p.save()
        p.setClipPath(self._path, Qt.IntersectClip)
        if self._pixmap is not None:
            p.drawPixmap(r.toRect(), self._pixmap)
        else:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0.0, col(40, 42, 48, 236))
            g.setColorAt(1.0, col(13, 13, 17, 242))
            p.fillRect(r, QBrush(g))
            paint_icon(p, "note", r.center().x(), r.center().y(), 46.0,
                       col(205, 207, 218, 68))
        # polished glass sheen
        g = QLinearGradient(r.left(), r.top(), r.left() + 70, r.top() + 105)
        g.setColorAt(0.0, col(255, 255, 255, 24))
        g.setColorAt(0.6, col(255, 255, 255, 0))
        p.fillRect(r, QBrush(g))
        g = QLinearGradient(r.left(), r.bottom() - 42, r.left(), r.bottom())
        g.setColorAt(0.0, col(0, 0, 0, 0))
        g.setColorAt(1.0, col(0, 0, 0, 72))
        p.fillRect(r, QBrush(g))
        p.restore()
        # bevel frame (silver top-left, album accent hint lower-right)
        p.setBrush(Qt.NoBrush)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0.0, col(255, 255, 255, 72))
        g.setColorAt(0.55, col(210, 214, 224, 42))
        g.setColorAt(1.0, with_alpha(self.accent, 112))
        p.setPen(QPen(QBrush(g), 1.25))
        p.drawPath(self._path)
        inner = QPainterPath()
        inner.addRoundedRect(r.adjusted(1.7, 1.7, -1.7, -1.7), 9.4, 9.4)
        p.setPen(QPen(col(0, 0, 0, 115), 1.0))
        p.drawPath(inner)
        p.end()


class IconButton(QWidget):
    clicked = pyqtSignal()

    def __init__(self, kind, size=34, icon_size=21, tooltip="",
                 parent=None, bg_color=None):
        super().__init__(parent)
        self.kind = kind
        self.icon_size = float(icon_size)
        self.bg_color = bg_color
        self._hover = False
        self._pressed = False
        self.active = False
        self.secondary = False
        self.smart = False       # genuine Smart Shuffle state only
        self.liked = False
        self.playing = False
        self.muted = False
        self.accent = QColor(210, 216, 228)
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAttribute(Qt.WA_Hover, True)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed:
            self._pressed = False
            self.update()
            if self.rect().contains(event.pos()):
                self.clicked.emit()
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        if self.kind == "playpause":
            self._paint_playpause(p, cx, cy)
            p.end()
            return
        if self._hover or self._pressed:
            r = self.width() * 0.5
            a = 38 if self._pressed else 22
            hl = mix_color(self.accent, QColor(255, 255, 255), 0.50)
            rg = QRadialGradient(QPointF(cx, cy), r)
            rg.setColorAt(0.0, with_alpha(hl, a))
            rg.setColorAt(0.65, with_alpha(hl, max(0, a - 9)))
            rg.setColorAt(1.0, with_alpha(hl, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(rg))
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        accent_bright = with_alpha(
            mix_color(self.accent, QColor(255, 255, 255), 0.12), 250)
        accent_dim = with_alpha(
            mix_color(self.accent, QColor(255, 255, 255), 0.08), 240)
        hover_color = with_alpha(
            mix_color(self.accent, QColor(255, 255, 255), 0.58), 244)
        normal_color = col(221, 223, 230, 222)

        if self.kind == "heart":
            if self.liked:
                color = accent_bright
            else:
                color = hover_color if self._hover else col(228, 228, 234, 232)
            paint_icon(p, "heart", cx, cy, self.icon_size, color,
                       filled=self.liked)

        elif self.kind == "shuffle":
            if self.active:
                color = accent_bright
            else:
                color = hover_color if self._hover else normal_color
            paint_icon(p, "shuffle", cx, cy, self.icon_size, color)
            if self.smart:
                # Small sparkle at the upper-right: shown ONLY for a genuine
                # Smart Shuffle state (not exposed by MPRIS or the Web API).
                paint_icon(p, "star", cx + 17.0, cy - 10.5, 31.0,
                           with_alpha(self.accent, 34))
                paint_icon(p, "star", cx + 17.0, cy - 10.5, 21.0,
                           with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.15), 250))

        elif self.kind == "repeat":
            if self.active:
                color = accent_dim
            else:
                color = hover_color if self._hover else normal_color
            paint_icon(p, "repeat", cx, cy, self.icon_size, color)
            if self.active and self.secondary:
                f = QFont(FONT_FAMILY)
                f.setPixelSize(8)
                f.setWeight(QFont.Bold)
                p.setFont(f)
                p.setPen(color)
                p.drawText(QRectF(cx - 6, cy - 6.5, 12, 13),
                           int(Qt.AlignCenter), "1")

        elif self.kind == "spotify":
            color = col(238, 239, 244, 242) if self._hover else col(225, 226, 232, 228)
            paint_icon(p, "spotify", cx, cy, self.icon_size, color)

        elif self.kind == "device":
            color = col(241, 241, 246, 238) if self._hover else col(223, 223, 230, 220)
            paint_icon(p, "device", cx, cy, self.icon_size, color,
                       bg_color=self.bg_color)

        elif self.kind == "volume":
            color = col(243, 243, 247, 242) if self._hover else col(232, 232, 237, 232)
            paint_icon(p, "mute" if self.muted else "volume",
                       cx, cy, self.icon_size, color)

        elif self.kind in ("prev", "next"):
            color = col(247, 247, 250, 248) if self._hover else col(229, 229, 234, 230)
            paint_icon(p, self.kind, cx, cy, self.icon_size, color)

        else:
            if self.active:
                color = accent_bright
            else:
                color = hover_color if self._hover else normal_color
            paint_icon(p, self.kind, cx, cy, self.icon_size, color)
        p.end()

    def _paint_playpause(self, p, cx, cy):
        r = min(self.width(), self.height()) / 2.0 - 1.5
        playing = self.playing
        accent = QColor(self.accent)
        accent_glow = mix_color(accent, QColor(255, 255, 255), 0.12)
        # Outer soft album-accent glow when playing (restrained halo)
        if playing:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(with_alpha(accent_glow, 20), 5.0))
            p.drawEllipse(QPointF(cx, cy), r + 1.5, r + 1.5)
            p.setPen(QPen(with_alpha(accent_glow, 9), 9.0))
            p.drawEllipse(QPointF(cx, cy), r + 3.2, r + 3.2)
        # Dark glass disc
        rg = QRadialGradient(QPointF(cx - r * 0.35, cy - r * 0.4), r * 1.85)
        if self._hover:
            rg.setColorAt(0.0, col(54, 55, 62, 246))
            rg.setColorAt(0.55, col(29, 30, 35, 248))
            rg.setColorAt(1.0, col(10, 10, 13, 250))
        else:
            rg.setColorAt(0.0, col(42, 43, 49, 244))
            rg.setColorAt(0.55, col(22, 22, 27, 246))
            rg.setColorAt(1.0, col(8, 8, 11, 250))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col(255, 255, 255, 22), 1.1))
        p.drawEllipse(QPointF(cx, cy), r - 4.2, r - 4.2)
        # Ring: cool silver at the top-right blending into the current
        # artwork accent around the left, bottom and lower-right.
        g = QLinearGradient(cx + r * 0.68, cy - r * 0.72,
                            cx - r * 0.35, cy + r * 0.75)
        accent_mid = mix_color(accent, QColor(170, 174, 188), 0.34)
        accent_hi = mix_color(accent, QColor(255, 255, 255), 0.16)
        if playing:
            g.setColorAt(0.00, col(154, 150, 160, 190))
            g.setColorAt(0.18, mix_color(col(120, 112, 122, 176), accent, 0.25))
            g.setColorAt(0.36, with_alpha(accent_mid, 202))
            g.setColorAt(0.54, with_alpha(mix_color(accent, accent_hi, 0.35), 228))
            g.setColorAt(0.76, with_alpha(accent_hi, 248))
            g.setColorAt(1.00, with_alpha(accent, 246))
        else:
            g.setColorAt(0.00, col(168, 170, 180, 138))
            g.setColorAt(0.35, col(144, 146, 156, 126))
            g.setColorAt(0.58, with_alpha(accent_mid, 156))
            g.setColorAt(0.82, with_alpha(accent_hi, 184))
            g.setColorAt(1.00, with_alpha(accent, 174))
        p.setPen(QPen(QBrush(g), 2.9, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(QPointF(cx, cy), r - 1.7, r - 1.7)
        # Subtle specular arc top-left
        p.setPen(QPen(col(255, 255, 255, 62 if playing else 76), 1.3,
                      Qt.SolidLine, Qt.RoundCap))
        rr = r - 2.9
        p.drawArc(QRectF(cx - rr, cy - rr, rr * 2, rr * 2), 108 * 16, 52 * 16)
        glyph = col(246, 246, 249, 250)
        if playing:
            # Two rounded pause bars (reference: ~6 x 23 px, gap ~6.5 px)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(glyph))
            for dx in (-6.25, 6.25):
                p.drawRoundedRect(QRectF(cx + dx - 2.95, cy - 11.6,
                                         5.9, 23.2), 2.6, 2.6)
        else:
            tri = QPainterPath()
            tri.moveTo(cx - 6.2, cy - 11.4)
            tri.lineTo(cx + 11.2, cy)
            tri.lineTo(cx - 6.2, cy + 11.4)
            tri.closeSubpath()
            p.setPen(QPen(glyph, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(QBrush(glyph))
            p.drawPath(tri)


class VolumeSlider(QWidget):
    valueChanged = pyqtSignal(float)
    released = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(148, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Volume")
        self._value = 1.0
        self.is_dragging = False
        self._hover = False
        self.accent = QColor(210, 216, 228)
        self.setAttribute(Qt.WA_Hover, True)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_value(self, value):
        value = max(0.0, min(1.0, float(value)))
        if self.is_dragging:
            return
        if abs(value - self._value) > 1e-4:
            self._value = value
            self.update()

    def _set_from_x(self, x):
        frac = (x - 8.0) / float(self.width() - 16)
        frac = max(0.0, min(1.0, frac))
        if abs(frac - self._value) > 1e-4:
            self._value = frac
            self.update()
            self.valueChanged.emit(frac)

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        if not self.is_dragging:
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.is_dragging = True
            self._hover = True
            self._set_from_x(event.x())
            self.update()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.is_dragging:
            self._set_from_x(event.x())
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.is_dragging:
            self._set_from_x(event.x())
            self.is_dragging = False
            self.update()
            self.released.emit()
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cy = self.height() / 2.0
        x0 = 8.0
        x1 = self.width() - 8.0
        # Unfilled groove: recessed dark slot (reference shows a dark channel)
        groove = QPainterPath()
        groove.addRoundedRect(QRectF(x0, cy - 1.4, x1 - x0, 2.8), 1.4, 1.4)
        p.fillPath(groove, col(0, 0, 0, 150))
        p.setPen(QPen(col(255, 255, 255, 12), 0.7))
        p.setBrush(Qt.NoBrush)
        p.drawPath(groove)
        fill_w = (x1 - x0) * self._value
        if fill_w > 0.6:
            fp = QPainterPath()
            fp.addRoundedRect(QRectF(x0, cy - 1.45, max(fill_w, 3.0), 2.9), 1.45, 1.45)
            g = QLinearGradient(x0, 0, x0 + max(fill_w, 1.0), 0)
            g.setColorAt(0.0, with_alpha(shade_color(self.accent, 0.78), 242))
            g.setColorAt(1.0, with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.28), 250))
            p.fillPath(fp, QBrush(g))
            if fill_w > 5.0:
                hi = QPainterPath()
                hi.addRoundedRect(QRectF(x0 + 0.8, cy - 1.2,
                                         fill_w - 1.6, 0.8), 0.4, 0.4)
                p.fillPath(hi, col(255, 255, 255, 56))
        hx = x0 + (x1 - x0) * self._value
        rad = 6.0 + (1.2 if self.is_dragging else (0.6 if self._hover else 0.0))
        if self._hover or self.is_dragging:
            rg = QRadialGradient(QPointF(hx, cy), rad + 7.0)
            rg.setColorAt(0.0, with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.45), 54))
            rg.setColorAt(1.0, with_alpha(self.accent, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(rg))
            p.drawEllipse(QPointF(hx, cy), rad + 7.0, rad + 7.0)
        rg = QRadialGradient(QPointF(hx - 1.8, cy - 2.6), rad * 1.9)
        rg.setColorAt(0.0, col(255, 255, 255, 254))
        rg.setColorAt(0.55, col(232, 232, 238, 250))
        rg.setColorAt(1.0, col(176, 177, 188, 246))
        p.setPen(QPen(col(255, 255, 255, 80), 0.9))
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(hx, cy), rad, rad)
        p.end()


class SeekBar(QWidget):
    seekPreview = pyqtSignal(float)
    seekRequested = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(728, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Seek")
        self._value = 0.0
        self.is_dragging = False
        self._hover = False
        self.accent = QColor(210, 216, 228)
        self.setAttribute(Qt.WA_Hover, True)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_value(self, frac):
        if self.is_dragging:
            return
        frac = max(0.0, min(1.0, float(frac)))
        if abs(frac - self._value) > 1e-5:
            self._value = frac
            self.update()

    def _set_from_x(self, x):
        frac = (x - 10.0) / float(self.width() - 20)
        frac = max(0.0, min(1.0, frac))
        self._value = frac
        self.update()
        self.seekPreview.emit(frac)

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        if not self.is_dragging:
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.is_dragging = True
            self._hover = True
            self._set_from_x(event.x())
            self.update()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.is_dragging:
            self._set_from_x(event.x())
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.is_dragging:
            self._set_from_x(event.x())
            self.is_dragging = False
            self.update()
            self.seekRequested.emit(self._value)
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        x0 = 10.0
        x1 = self.width() - 10.0
        cy = self.height() / 2.0
        track = QPainterPath()
        track.addRoundedRect(QRectF(x0, cy - 1.5, x1 - x0, 3.0), 1.5, 1.5)
        g = QLinearGradient(0, cy - 1.5, 0, cy + 1.5)
        g.setColorAt(0.0, col(255, 255, 255, 54))
        g.setColorAt(1.0, col(255, 255, 255, 46))
        p.fillPath(track, QBrush(g))
        fill_w = (x1 - x0) * self._value
        ac = QColor(self.accent)
        if fill_w > 0.6:
            glow_end = max(x0 + 5.0, x0 + fill_w - 1.0)
            p.setPen(QPen(with_alpha(ac, 42), 7.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x0 + 4.0, cy), QPointF(glow_end, cy))
            fp = QPainterPath()
            fp.addRoundedRect(QRectF(x0, cy - 1.7, max(fill_w, 3.0), 3.4), 1.7, 1.7)
            g = QLinearGradient(x0, 0, x1, 0)
            g.setColorAt(0.0, with_alpha(shade_color(ac, 0.78), 248))
            g.setColorAt(0.5, with_alpha(ac, 250))
            g.setColorAt(1.0, with_alpha(mix_color(ac, QColor(255, 255, 255), 0.28), 250))
            p.fillPath(fp, QBrush(g))
            if fill_w > 6.0:
                hi = QPainterPath()
                hi.addRoundedRect(QRectF(x0 + 1.0, cy - 1.35,
                                         fill_w - 2.0, 1.0), 0.5, 0.5)
                p.fillPath(hi, col(255, 255, 255, 62))
        hx = x0 + (x1 - x0) * self._value
        rad = 6.1 + (1.2 if self.is_dragging else (0.5 if self._hover else 0.0))
        rg = QRadialGradient(QPointF(hx, cy), rad + 7.0)
        rg.setColorAt(0.0, with_alpha(ac, 78))
        rg.setColorAt(0.55, with_alpha(ac, 26))
        rg.setColorAt(1.0, with_alpha(ac, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(hx, cy), rad + 7.5, rad + 7.5)
        rg = QRadialGradient(QPointF(hx - 1.6, cy - 2.4), rad * 1.9)
        rg.setColorAt(0.0, mix_color(ac, QColor(255, 255, 255), 0.62))
        rg.setColorAt(0.5, mix_color(ac, QColor(255, 255, 255), 0.24))
        rg.setColorAt(1.0, shade_color(ac, 0.82))
        p.setPen(QPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.55), 88), 0.9))
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(hx, cy), rad, rad)
        p.end()


class SourcePill(QWidget):
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(280, 38)
        self.setCursor(Qt.PointingHandCursor)
        self._text = "Playing from Spotify"
        self._hover = False
        self._pressed = False
        self._open = False
        self.accent = QColor(210, 216, 228)
        self.setAttribute(Qt.WA_Hover, True)
        self.setToolTip(self._text)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_text(self, text):
        text = text or "Playing from Spotify"
        if text != self._text:
            self._text = text
            self.setToolTip(text)
            self.update()

    def set_open(self, is_open):
        if is_open != self._open:
            self._open = is_open
            self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed:
            self._pressed = False
            self.update()
            if self.rect().contains(event.pos()):
                self.clicked.emit()
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        radius = (h - 2.0) / 2.0
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        draw_soft_shadow(p, path, 0.0, 3.0, 5.5, 88, 6)

        g = QLinearGradient(0, 0, 0, h)
        if self._pressed:
            g.setColorAt(0.0, col(18, 19, 23, 246))
            g.setColorAt(0.55, col(12, 13, 16, 247))
            g.setColorAt(1.0, col(8, 8, 11, 249))
        elif self._hover:
            g.setColorAt(0.0, col(38, 39, 46, 244))
            g.setColorAt(0.55, col(22, 23, 28, 246))
            g.setColorAt(1.0, col(12, 12, 16, 248))
        else:
            g.setColorAt(0.0, col(28, 29, 34, 242))
            g.setColorAt(0.55, col(17, 18, 22, 244))
            g.setColorAt(1.0, col(10, 10, 13, 246))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)

        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        rg = QRadialGradient(QPointF(w - 16.0, h * 0.56), 64.0)
        rg.setColorAt(0.0, with_alpha(self.accent, (48 if self._open else 38) if self._hover else (30 if self._open else 22)))
        rg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setBrush(QBrush(rg))
        p.drawPath(path)
        # top rim highlight inside the edge
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, col(255, 255, 255, 98 if self._hover else 78))
        g.setColorAt(0.45, mix_color(col(198, 201, 212, 48), self.accent, 0.18))
        g.setColorAt(1.0, with_alpha(self.accent, 70 if self._open else 44))
        p.setPen(QPen(QBrush(g), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        inner = QPainterPath()
        inner.addRoundedRect(rect.adjusted(2.8, 2.8, -2.8, -2.8),
                             radius - 2.8, radius - 2.8)
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, col(255, 255, 255, 26))
        g.setColorAt(0.55, col(255, 255, 255, 6))
        g.setColorAt(1.0, col(255, 255, 255, 2))
        p.setPen(QPen(QBrush(g), 1.1))
        p.drawPath(inner)
        # inner top shadow to seat the pill in the glass
        g = QLinearGradient(0, 2, 0, 14)
        g.setColorAt(0.0, col(0, 0, 0, 56))
        g.setColorAt(1.0, col(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(3, 2, w - 6, 12))
        g = QLinearGradient(0, 3, 0, h * 0.5)
        g.setColorAt(0.0, col(255, 255, 255, 16))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(3, 3, w - 6, h * 0.5))
        p.restore()

        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, col(255, 255, 255, 64))
        g.setColorAt(0.5, col(255, 255, 255, 26))
        g.setColorAt(1.0, col(255, 255, 255, 18))
        p.setPen(QPen(QBrush(g), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        paint_icon(p, "list", 27.2, h / 2.0 + 0.6, 23.5, col(238, 238, 243, 242))

        font = QFont(FONT_FAMILY)
        font.setPixelSize(13)
        font.setWeight(QFont.Medium)
        p.setFont(font)
        fm = QFontMetrics(font)
        text_rect = QRectF(57.0, 0.0, w - 57.0 - 42.0, h)
        elided = fm.elidedText(self._text, Qt.ElideRight, int(text_rect.width()))
        p.setPen(col(246, 246, 249, 246 if self._hover else 238))
        p.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter), elided)

        p.save()
        p.translate(w - 21.0, h / 2.0 + 0.7)
        p.setPen(QPen(col(224, 225, 232, 236), 2.0, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([
            QPointF(-6.2, -2.0), QPointF(0.0, 2.8), QPointF(6.2, -2.0),
        ]))
        p.restore()
        p.end()


class SourceMenu(QWidget):
    """Glass dropdown listing Liked Songs + the user's real Spotify playlists.

    Geometry is modelled on the reference design: a narrow (~176px) dark glass
    card with a full-bleed coral active row, 24px playlist rows and a footer.
    """

    playlistChosen = pyqtSignal(str, str, bool)   # uri, label, is_liked
    connectRequested = pyqtSignal()
    retryRequested = pyqtSignal()
    browseRequested = pyqtSignal()

    CARD_W = 176.0
    MARGIN = 10.0
    CARD_TOP = 8.0
    MARGIN_BOTTOM = 12.0
    CARD_PAD_TOP = 6.0
    CARD_PAD_TOP_PRIMARY = 1.5
    CARD_PAD_BOTTOM = 7.0
    PRIMARY_H = 32.0
    ROW_H = 24.3
    GAP_AFTER_PRIMARY = 3.5
    FOOTER_GAP = 3.0
    FOOTER_H = 26.0
    MAX_VISIBLE = 6
    ICON_DX = 20.2
    LABEL_DX = 41.5
    SEARCH_H = 26.0
    SEARCH_PAD_TOP = 6.0
    SEARCH_GAP_BOTTOM = 5.0
    QUERY_MAX = 80

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.hide()
        self._messages = []
        self._rows = []
        self._filtered_rows = []
        self._show_footer = True
        self._footer_text = "Browse Playlists…"
        self._hover_row = -1
        self._hover_footer = False
        self._scroll = 0
        self._selected = -1
        self._query = ""
        self._search_enabled = False
        self._search_rect = QRectF()
        self._search_clear_rect = QRectF()
        self._active_uri = None
        self._active_liked = False
        self._visible_n = 0
        self._card_h = 100.0
        self._row_rects = []
        self._footer_rect = QRectF()
        self._msg_boxes = []
        self._rows_top = 0.0
        self._footer_top = 0.0
        self.accent = QColor(210, 216, 228)
        self._font_msg = QFont(FONT_FAMILY)
        self._font_msg.setPixelSize(11)
        self._font_msg.setWeight(QFont.Normal)
        self._font_row = QFont(FONT_FAMILY)
        self._font_row.setPixelSize(13)
        self._font_row.setWeight(QFont.Normal)
        self._font_row_med = QFont(FONT_FAMILY)
        self._font_row_med.setPixelSize(13)
        self._font_row_med.setWeight(QFont.Medium)
        self._font_footer = QFont(FONT_FAMILY)
        self._font_footer.setPixelSize(12)
        self._font_footer.setWeight(QFont.Normal)
        self._font_search = QFont(FONT_FAMILY)
        self._font_search.setPixelSize(12)
        self._font_search.setWeight(QFont.Normal)
        self.setFixedSize(int(self.CARD_W + self.MARGIN * 2), 140)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_content(self, messages, rows, show_footer=True,
                    active_uri=None, active_liked=False,
                    footer_text="Browse Playlists…", search_enabled=False):
        self._messages = [m for m in (messages or []) if m]
        self._rows = list(rows or [])
        self._show_footer = bool(show_footer)
        self._footer_text = footer_text or "Browse Playlists…"
        self._active_uri = active_uri
        self._active_liked = active_liked
        self._search_enabled = bool(search_enabled)
        if not self._search_enabled:
            self._query = ""
        self._selected = -1
        # keep the previously hovered/scroll row stable but clamp scroll
        self._recompute()
        self._hover_row = -1
        self._hover_footer = False
        self.update()

    # ---- search / filtering ------------------------------------------------
    def reset_search(self):
        if self._query or self._scroll or self._selected != -1:
            self._query = ""
            self._scroll = 0
            self._selected = -1
            self._hover_row = -1
            self._recompute()
            self.update()

    def has_query(self):
        return bool(self._query)

    def clear_search(self):
        if self._query:
            self._query = ""
            self._scroll = 0
            self._selected = -1
            self._hover_row = -1
            self._recompute()
            self.update()

    def _set_query(self, text):
        text = (text or "")[:self.QUERY_MAX]
        if text == self._query:
            return
        self._query = text
        self._scroll = 0
        self._selected = -1
        self._hover_row = -1
        self._hover_footer = False
        self._recompute()
        self.update()

    def _filter_rows(self):
        tokens = self._query.casefold().split()
        if not tokens:
            return list(self._rows)
        out = []
        for row in self._rows:
            if row.get("kind") not in ("liked", "playlist"):
                continue
            label = (row.get("label") or "").casefold()
            if all(tok in label for tok in tokens):
                out.append(row)
        return out

    def _selectable_indices(self):
        return [i for i, r in enumerate(self._filtered_rows)
                if r.get("kind") in ("liked", "playlist")]

    def _move_selection(self, delta):
        idxs = self._selectable_indices()
        if not idxs:
            return
        if self._selected in idxs:
            pos = (idxs.index(self._selected) + delta) % len(idxs)
        else:
            pos = 0 if delta > 0 else len(idxs) - 1
        self._selected = idxs[pos]
        rank = pos
        if rank < self._scroll or rank >= self._scroll + self.MAX_VISIBLE:
            if rank < self._scroll:
                self._scroll = rank
            else:
                self._scroll = rank - self.MAX_VISIBLE + 1
            self._recompute()
        self.update()

    def _activate_selection(self):
        idxs = self._selectable_indices()
        if not idxs:
            return
        target = self._selected if self._selected in idxs else idxs[0]
        row = self._filtered_rows[target]
        kind = row.get("kind")
        if kind in ("liked", "playlist"):
            self.playlistChosen.emit(row["uri"], row["label"], kind == "liked")
        elif kind == "connect":
            self.connectRequested.emit()
        elif kind == "retry":
            self.retryRequested.emit()

    def handle_key(self, event):
        """Type-to-search / keyboard navigation while the dropdown is open."""
        if not self.isVisible():
            return False
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        alt = bool(mods & Qt.AltModifier)
        meta = bool(mods & Qt.MetaModifier)
        if key == Qt.Key_Backspace:
            if ctrl:
                self.clear_search()
            elif self._query:
                self._set_query(self._query[:-1])
            return True
        if key == Qt.Key_Delete:
            self.clear_search()
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self._activate_selection()
            return True
        if key == Qt.Key_Down:
            self._move_selection(1)
            return True
        if key == Qt.Key_Up:
            self._move_selection(-1)
            return True
        if key == Qt.Key_PageDown:
            self._move_selection(self.MAX_VISIBLE)
            return True
        if key == Qt.Key_PageUp:
            self._move_selection(-self.MAX_VISIBLE)
            return True
        if ctrl and key == Qt.Key_V:
            app = QApplication.instance()
            clip = app.clipboard().text() if app is not None else ""
            cleaned = "".join(ch for ch in clip
                              if ch.isprintable() and ch not in "\r\n\t")
            if cleaned:
                self._set_query(self._query + cleaned)
            return True
        if ctrl or alt or meta:
            return False
        text = event.text()
        if text:
            cleaned = "".join(ch for ch in text if ch.isprintable())
            if cleaned:
                self._set_query(self._query + cleaned)
                return True
        return False

    def _row_height(self, row):
        return self.PRIMARY_H if self._is_primary(row, 0) else self.ROW_H

    def _is_primary(self, row, idx):
        kind = row.get("kind")
        if row.get("primary"):
            return True
        if kind == "liked" and self._active_liked:
            return True
        if kind == "playlist" and self._active_uri and row.get("uri") == self._active_uri:
            return True
        return False

    def _recompute(self):
        fm_msg = QFontMetrics(self._font_msg)
        text_w = int(self.CARD_W - 26.0)
        self._filtered_rows = self._filter_rows()
        # Search field sits at the top of the card when enabled
        if self._search_enabled:
            self._search_rect = QRectF(
                self.MARGIN + 7.0,
                self.CARD_TOP + self.SEARCH_PAD_TOP,
                self.CARD_W - 14.0,
                self.SEARCH_H,
            )
            self._search_clear_rect = QRectF(
                self._search_rect.right() - 21.0,
                self._search_rect.top() + 4.0, 18.0, 18.0,
            )
            search_block = (self.SEARCH_PAD_TOP + self.SEARCH_H
                            + self.SEARCH_GAP_BOTTOM)
        else:
            self._search_rect = QRectF()
            self._search_clear_rect = QRectF()
            search_block = 0.0
        # messages first (shown above the rows when present)
        msgs = list(self._messages)
        q = self._query.strip()
        if (q and not self._filtered_rows and not msgs):
            msgs.append("No matching playlists")
        if (self._selected >= 0
                and self._selected not in self._selectable_indices()):
            self._selected = -1
        msg_h = 0.0
        self._msg_boxes = []
        y = self.CARD_TOP + (search_block + 5.0 if self._search_enabled else 10.0)
        for msg in msgs:
            bounds = fm_msg.boundingRect(
                QRect(0, 0, text_w, 1000),
                int(Qt.TextWordWrap | Qt.AlignLeft), msg,
            )
            h = float(bounds.height()) + 2.0
            self._msg_boxes.append((QRectF(self.MARGIN + 13.0, y, text_w, h), msg))
            y += h + 1.0
            msg_h += h + 1.0
        if msgs:
            msg_h += 4.0
        n_filtered = len(self._filtered_rows)
        self._visible_n = min(n_filtered, self.MAX_VISIBLE)
        max_scroll = max(0, n_filtered - self.MAX_VISIBLE)
        self._scroll = max(0, min(self._scroll, max_scroll))
        # Determine heights of visible rows
        visible = list(range(self._scroll, self._scroll + self._visible_n))
        first_primary = (
            bool(visible)
            and self._is_primary(self._filtered_rows[visible[0]], visible[0])
        )
        top_pad = self.CARD_PAD_TOP_PRIMARY if first_primary else self.CARD_PAD_TOP
        content_top = self.CARD_TOP + search_block + top_pad + msg_h
        self._rows_top = content_top
        self._row_rects = []
        row_heights = {}
        y = content_top
        prev_primary = False
        for i in visible:
            row = self._filtered_rows[i]
            primary = self._is_primary(row, i)
            h = self.PRIMARY_H if primary else self.ROW_H
            if prev_primary and not primary:
                y += self.GAP_AFTER_PRIMARY
            if primary:
                rect = QRectF(self.MARGIN + 1.0, y, self.CARD_W - 2.0, h)
            else:
                rect = QRectF(self.MARGIN + 5.0, y, self.CARD_W - 10.0, h)
            self._row_rects.append((i, rect))
            row_heights[i] = h
            y += h
            prev_primary = primary
        rows_bottom = y
        if self._show_footer:
            self._footer_top = rows_bottom + self.FOOTER_GAP
            self._footer_rect = QRectF(
                self.MARGIN + 4.0, self._footer_top + 1.0,
                self.CARD_W - 8.0, self.FOOTER_H - 2.0,
            )
            content_bottom = self._footer_top + self.FOOTER_H
        else:
            self._footer_rect = QRectF()
            self._footer_top = rows_bottom
            content_bottom = rows_bottom
        if not self._filtered_rows and not msgs:
            content_bottom = self.CARD_TOP + search_block + top_pad + 8.0
        self._card_h = (content_bottom - self.CARD_TOP) + self.CARD_PAD_BOTTOM
        total_h = int(round(self.CARD_TOP + self._card_h + self.MARGIN_BOTTOM))
        self.setFixedSize(int(self.CARD_W + self.MARGIN * 2), total_h)

    def _card_rect(self):
        return QRectF(self.MARGIN, self.CARD_TOP, self.CARD_W, self._card_h)

    def _paint_search(self, p):
        rect = self._search_rect
        if rect.isEmpty():
            return
        path = QPainterPath()
        path.addRoundedRect(rect, 7.5, 7.5)
        g = QLinearGradient(0, rect.top(), 0, rect.bottom())
        g.setColorAt(0.0, col(10, 10, 12, 238))
        g.setColorAt(1.0, col(19, 20, 23, 228))
        p.setPen(QPen(col(255, 255, 255, 52 if self._query else 34), 1.0))
        p.setBrush(QBrush(g))
        p.drawPath(path)
        # Magnifier glyph
        cx = rect.left() + 13.0
        cy = rect.center().y() - 0.4
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col(186, 188, 200, 230), 1.4, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(QPointF(cx, cy), 4.1, 4.1)
        p.drawLine(QPointF(cx + 3.0, cy + 3.0), QPointF(cx + 6.2, cy + 6.2))
        p.setFont(self._font_search)
        fm = QFontMetrics(self._font_search)
        has_clear = bool(self._query)
        right = rect.right() - (23.0 if has_clear else 8.0)
        left = rect.left() + 24.0
        text_rect = QRectF(left, rect.top(), max(10.0, right - left), rect.height())
        if self._query:
            drawn = fm.elidedText(self._query, Qt.ElideLeft, int(text_rect.width()))
            p.setPen(col(242, 243, 248, 250))
            p.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter), drawn)
            tw = fm.horizontalAdvance(drawn)
            caret_x = left + min(tw + 1.6, max(0.0, text_rect.width() - 1.0))
            p.setPen(QPen(with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.2), 235), 1.3))
            p.drawLine(QPointF(caret_x, rect.center().y() - 6.0),
                       QPointF(caret_x, rect.center().y() + 6.0))
            cr = self._search_clear_rect
            p.setPen(QPen(col(200, 202, 214, 225), 1.3, Qt.SolidLine, Qt.RoundCap))
            ccx, ccy = cr.center().x(), cr.center().y()
            p.drawLine(QPointF(ccx - 3.6, ccy - 3.6), QPointF(ccx + 3.6, ccy + 3.6))
            p.drawLine(QPointF(ccx - 3.6, ccy + 3.6), QPointF(ccx + 3.6, ccy - 3.6))
        else:
            p.setPen(col(146, 148, 160, 228))
            p.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter),
                       fm.elidedText("Search playlists…", Qt.ElideRight,
                                     int(text_rect.width())))

    def _row_at(self, pos):
        for idx, rect in self._row_rects:
            if rect.contains(pos):
                return idx
        return -1

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        if self._hover_row != -1 or self._hover_footer:
            self._hover_row = -1
            self._hover_footer = False
            self.update()

    def mouseMoveEvent(self, event):
        pos = event.pos()
        if self._search_enabled and self._search_rect.contains(pos):
            new_row, new_footer = -1, False
        elif self._show_footer and self._footer_rect.contains(pos):
            new_row, new_footer = -1, True
        else:
            new_row, new_footer = self._row_at(pos), False
        if new_row != self._hover_row or new_footer != self._hover_footer:
            self._hover_row = new_row
            self._hover_footer = new_footer
            self.update()

    def wheelEvent(self, event):
        if len(self._filtered_rows) <= self.MAX_VISIBLE:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        step = -1 if delta > 0 else 1
        max_scroll = max(0, len(self._filtered_rows) - self.MAX_VISIBLE)
        new_scroll = max(0, min(max_scroll, self._scroll + step))
        if new_scroll != self._scroll:
            self._scroll = new_scroll
            self._recompute()
            self._hover_row = self._row_at(event.pos())
            self.update()
            event.accept()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            self.activateWindow()
            return
        pos = event.pos()
        if self._search_enabled and self._search_rect.contains(pos):
            if self._query and self._search_clear_rect.contains(pos):
                self.clear_search()
            event.accept()
            return
        if self._show_footer and self._footer_rect.contains(pos):
            self.browseRequested.emit()
            event.accept()
            return
        idx = self._row_at(pos)
        if idx >= 0:
            row = self._filtered_rows[idx]
            kind = row.get("kind")
            if kind in ("liked", "playlist"):
                self.playlistChosen.emit(row["uri"], row["label"], kind == "liked")
            elif kind == "connect":
                self.connectRequested.emit()
            elif kind == "retry":
                self.retryRequested.emit()
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        card = self._card_rect()
        path = QPainterPath()
        path.addRoundedRect(card, 10.5, 10.5)
        draw_soft_shadow(p, path, 0.0, 4.5, 8.5, 140, 8)

        # Dark glass card body
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(30, 31, 34, 251))
        g.setColorAt(0.35, col(24, 25, 27, 252))
        g.setColorAt(1.0, col(15, 15, 17, 253))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)

        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        rg = QRadialGradient(QPointF(card.right() - 10, card.top() + 26), 110)
        rg.setColorAt(0.0, with_alpha(self.accent, 32))
        rg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setBrush(QBrush(rg))
        p.drawPath(path)
        g = QLinearGradient(0, card.top(), 0, card.top() + 40)
        g.setColorAt(0.0, col(255, 255, 255, 22))
        g.setColorAt(0.3, col(255, 255, 255, 6))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(card.left(), card.top(), card.width(), 40))

        # Right side of the card sits slightly deeper in shadow
        g = QLinearGradient(card.left(), 0, card.right(), 0)
        g.setColorAt(0.0, col(255, 255, 255, 8))
        g.setColorAt(0.35, col(255, 255, 255, 2))
        g.setColorAt(1.0, col(0, 0, 0, 26))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(card.left(), card.top(), card.width(), card.height()))
        # Subtle album-accent reflection bleeding down from the active row
        rg = QRadialGradient(QPointF(card.center().x(), card.top() + 44), 52)
        rg.setColorAt(0.0, with_alpha(self.accent, 10))
        rg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setBrush(QBrush(rg))
        p.drawRect(QRectF(card.left(), card.top(), card.width(), 110))

        if self._search_enabled:
            self._paint_search(p)

        # Rows (drawn first so messages stay above)
        for idx, rect in self._row_rects:
            row = self._filtered_rows[idx]
            kind = row.get("kind")
            primary = self._is_primary(row, idx)
            hovered = (idx == self._hover_row) and not primary
            selected = (idx == self._selected) and not primary
            if primary:
                ac = self.accent
                row_path = QPainterPath()
                row_path.addRoundedRect(rect, 8.5, 8.5)
                g = QLinearGradient(rect.left(), 0, rect.right(), 0)
                g.setColorAt(0.00, with_alpha(mix_color(ac, QColor(255, 255, 255), 0.14), 238))
                g.setColorAt(0.03, with_alpha(shade_color(ac, 0.78), 232))
                g.setColorAt(0.07, with_alpha(shade_color(ac, 0.45), 230))
                g.setColorAt(0.16, with_alpha(mix_color(QColor(38, 34, 40), ac, 0.22), 228))
                g.setColorAt(0.50, with_alpha(mix_color(QColor(34, 31, 37), ac, 0.18), 228))
                g.setColorAt(0.88, with_alpha(mix_color(QColor(36, 32, 38), ac, 0.20), 228))
                g.setColorAt(0.96, with_alpha(shade_color(ac, 0.48), 230))
                g.setColorAt(1.00, with_alpha(shade_color(ac, 0.70), 232))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(g))
                p.drawPath(row_path)
                p.save()
                p.setClipPath(row_path, Qt.IntersectClip)
                g = QLinearGradient(0, rect.top(), 0, rect.top() + 13)
                g.setColorAt(0.0, col(255, 255, 255, 48))
                g.setColorAt(1.0, col(255, 255, 255, 0))
                p.setBrush(QBrush(g))
                p.drawRect(QRectF(rect.left(), rect.top(), rect.width(), 13))
                g = QLinearGradient(0, rect.bottom() - 14, 0, rect.bottom())
                g.setColorAt(0.0, col(0, 0, 0, 0))
                g.setColorAt(1.0, col(0, 0, 0, 44))
                p.setBrush(QBrush(g))
                p.drawRect(QRectF(rect.left(), rect.bottom() - 14, rect.width(), 14))
                p.restore()
                g = QLinearGradient(rect.left(), 0, rect.right(), 0)
                g.setColorAt(0.0, with_alpha(mix_color(ac, QColor(255, 255, 255), 0.5), 178))
                g.setColorAt(0.45, with_alpha(ac, 70))
                g.setColorAt(0.85, with_alpha(ac, 56))
                g.setColorAt(1.0, with_alpha(mix_color(ac, QColor(255, 255, 255), 0.25), 100))
                p.setPen(QPen(QBrush(g), 1.0))
                p.setBrush(Qt.NoBrush)
                p.drawPath(row_path)
                text_color = with_alpha(mix_color(ac, QColor(255, 255, 255), 0.72), 250)
                icon_color = with_alpha(mix_color(ac, QColor(255, 255, 255), 0.12), 252)
                font = self._font_row_med
                heart_filled = (kind == "liked")
            else:
                if hovered or selected:
                    hp = QPainterPath()
                    hp.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
                    fill_a = 34 if selected else 20
                    line_a = 74 if selected else 32
                    p.setPen(QPen(with_alpha(self.accent, line_a) if selected else col(255, 255, 255, line_a), 1.0))
                    p.setBrush(with_alpha(self.accent, fill_a) if selected else col(255, 255, 255, fill_a))
                    p.drawPath(hp)
                    text_color = col(250, 250, 252, 250 if selected else 244)
                    icon_color = with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.35), 246 if selected else 240)
                else:
                    text_color = col(236, 237, 242, 246)
                    icon_color = col(218, 219, 228, 242)
                font = self._font_row
                heart_filled = bool(row.get("heart_filled"))

            icon = row.get("icon") or "note"
            ix = card.left() + self.ICON_DX
            iy = rect.center().y()
            if icon == "heart":
                paint_icon(p, "heart", ix, iy, 19.0, icon_color, filled=heart_filled)
            elif icon == "note":
                paint_icon(p, "note", ix, iy, 18.5, icon_color)
            elif icon == "spotify":
                paint_icon(p, "spotify", ix, iy, 17.5, icon_color)
            elif icon == "retry":
                paint_icon(p, "retry", ix, iy, 18.5, icon_color)
            p.setFont(font)
            fm = QFontMetrics(font)
            label_rect = QRectF(card.left() + self.LABEL_DX, rect.top(),
                                card.right() - 8.0 - (card.left() + self.LABEL_DX),
                                rect.height())
            elided = fm.elidedText(row.get("label") or "", Qt.ElideRight,
                                   int(label_rect.width()))
            p.setPen(text_color)
            p.drawText(label_rect, int(Qt.AlignLeft | Qt.AlignVCenter), elided)

        # Messages
        p.setFont(self._font_msg)
        p.setPen(col(203, 204, 213, 232))
        for box, msg in self._msg_boxes:
            p.drawText(box, int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), msg)

        # Footer divider
        if self._show_footer:
            fy = self._footer_top
            p.setPen(QPen(col(255, 255, 255, 26), 1.0))
            p.drawLine(QPointF(card.left() + 8.0, fy),
                       QPointF(card.right() - 8.0, fy))

        # Scroll indicator
        n_filtered = len(self._filtered_rows)
        if n_filtered > self.MAX_VISIBLE and self._visible_n > 0:
            track_x = card.right() - 4.2
            first_rect = self._row_rects[0][1] if self._row_rects else QRectF()
            last_rect = self._row_rects[-1][1] if self._row_rects else QRectF()
            track_top = first_rect.top() + 3.0
            track_h = max(10.0, (last_rect.bottom() - first_rect.top()) - 6.0)
            total = float(n_filtered)
            thumb_h = max(14.0, track_h * self._visible_n / total)
            max_scroll = float(n_filtered - self.MAX_VISIBLE)
            thumb_top = track_top + (track_h - thumb_h) * (
                self._scroll / max_scroll if max_scroll else 0.0
            )
            p.setPen(Qt.NoPen)
            p.setBrush(col(255, 255, 255, 24))
            p.drawRoundedRect(QRectF(track_x, track_top, 2.0, track_h), 1.0, 1.0)
            p.setBrush(col(255, 255, 255, 86))
            p.drawRoundedRect(QRectF(track_x, thumb_top, 2.0, thumb_h), 1.0, 1.0)

        # Footer content
        if self._show_footer:
            if self._hover_footer:
                fp = QPainterPath()
                fp.addRoundedRect(self._footer_rect, 7.0, 7.0)
                p.setPen(QPen(col(255, 255, 255, 22), 1.0))
                p.setBrush(col(255, 255, 255, 14))
                p.drawPath(fp)
            p.setFont(self._font_footer)
            p.setPen(col(244, 244, 248, 244) if self._hover_footer
                     else col(230, 231, 238, 240))
            text_rect = QRectF(card.left() + self.LABEL_DX, self._footer_top + 1.0,
                               card.width() - self.LABEL_DX - 34.0, self.FOOTER_H - 1.0)
            p.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter),
                       self._footer_text)
            paint_icon(p, "external", card.right() - 19.5,
                       self._footer_top + self.FOOTER_H / 2.0, 18.5,
                       col(240, 240, 246, 242) if self._hover_footer
                       else col(212, 213, 224, 234))

        p.restore()

        # Bevel rim inside the card edge (strong silver left edge as in the ref)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 86))
        g.setColorAt(0.12, col(198, 201, 212, 48))
        g.setColorAt(0.6, col(140, 142, 154, 36))
        g.setColorAt(0.9, with_alpha(self.accent, 58))
        g.setColorAt(1.0, with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.18), 90))
        p.setPen(QPen(QBrush(g), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        inner = QPainterPath()
        inner.addRoundedRect(card.adjusted(3.0, 3.0, -3.0, -3.0), 8.0, 8.0)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 40))
        g.setColorAt(0.45, col(255, 255, 255, 6))
        g.setColorAt(1.0, col(255, 255, 255, 3))
        p.setPen(QPen(QBrush(g), 1.0))
        p.drawPath(inner)
        # bright specular along the left border
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 150))
        g.setColorAt(0.3, col(255, 255, 255, 224))
        g.setColorAt(0.72, col(220, 222, 232, 168))
        g.setColorAt(1.0, col(255, 255, 255, 60))
        p.setPen(QPen(QBrush(g), 1.3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(card.left() + 1.6, card.top() + 10.0),
                   QPointF(card.left() + 1.6, card.bottom() - 10.0))

        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 86))
        g.setColorAt(0.5, col(255, 255, 255, 30))
        g.setColorAt(1.0, col(255, 255, 255, 22))
        p.setPen(QPen(QBrush(g), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()


class Visualizer(QWidget):
    """Thin, restrained bar row drawn immediately above the playback timeline."""

    BARS = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFixedSize(553, 12)
        self.accent = QColor(210, 216, 228)
        self._levels = [0.0] * self.BARS
        self._playing = False
        self._real_feed = False
        self._enabled = True

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_enabled_state(self, enabled):
        self._enabled = bool(enabled)
        self.setVisible(self._enabled)
        self.update()

    def set_playing(self, playing):
        self._playing = bool(playing)

    def set_levels(self, levels):
        vals = []
        for value in list(levels)[:self.BARS]:
            try:
                vals.append(max(0.0, min(1.0, float(value))))
            except (TypeError, ValueError):
                vals.append(0.0)
        while len(vals) < self.BARS:
            vals.append(0.0)
        self._levels = vals
        self.update()

    def set_real_feed(self, real):
        self._real_feed = bool(real)

    def paintEvent(self, event):
        if not self._enabled:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        n = self.BARS
        w = float(self.width())
        h = float(self.height())
        spacing = w / n
        baseline = h - 1.0
        max_len = h - 2.2
        ac = QColor(self.accent)
        p.setOpacity(0.94 if self._playing else 0.58)
        for i, raw in enumerate(self._levels):
            lv = max(0.0, min(1.0, raw))
            # A tiny floor keeps the row visually continuous while quiet.
            length = max(1.6, lv * max_len)
            cx = spacing * (i + 0.5)
            y0 = baseline - length
            g = QLinearGradient(0, y0, 0, baseline)
            if lv < 0.04:
                p.setPen(Qt.NoPen)
                p.setBrush(with_alpha(ac, 92))
                p.drawEllipse(QPointF(cx, baseline - 0.8), 1.15, 1.15)
            else:
                g.setColorAt(0.0, with_alpha(mix_color(ac, QColor(255, 255, 255), 0.26), 238))
                g.setColorAt(0.55, with_alpha(ac, 214))
                g.setColorAt(1.0, with_alpha(shade_color(ac, 0.82), 128))
                p.setPen(QPen(QBrush(g), 2.35, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(cx, y0), QPointF(cx, baseline))
        p.end()


class CavaFeed(QObject):
    """Runs cava against the default Pulse/PipeWire monitor and emits 0..1 bands."""

    levels = pyqtSignal(list)
    stateChanged = pyqtSignal(str)   # "ok" | "unavailable"

    def __init__(self, bars=40, parent=None):
        super().__init__(parent)
        self._bars = int(bars)
        self._proc = None
        self._config_path = None
        self._buffer = ""
        self._reported_ok = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

    def start(self):
        if self._proc is not None:
            return
        if not shutil.which("cava"):
            self.stateChanged.emit("unavailable")
            return
        cfg = (
            "[general]\n"
            "bars = %d\n"
            "framerate = 30\n"
            "autosens = 1\n"
            "sensitivity = 120\n"
            "lower_cutoff_freq = 50\n"
            "higher_cutoff_freq = 10000\n"
            "[output]\n"
            "method = raw\n"
            "raw_target = /dev/stdout\n"
            "data_format = ascii\n"
            "ascii_max_range = 100\n"
            "bar_delimiter = 59\n"
            "frame_delimiter = 10\n"
            "[input]\n"
            "method = pulse\n"
            "source = auto\n"
            "[smoothing]\n"
            "noise_reduction = 0.77\n"
        ) % self._bars
        try:
            fd, path = tempfile.mkstemp(prefix="wubby-cava-", suffix=".conf")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(cfg)
            self._config_path = path
        except OSError:
            self.stateChanged.emit("unavailable")
            return
        self._buffer = ""
        self._reported_ok = False
        proc = QProcess(self)
        self._proc = proc
        proc.setProcessChannelMode(QProcess.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.readyReadStandardError.connect(self._drain_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        proc.start("cava", ["-p", self._config_path])
        if not proc.waitForStarted(900):
            self._cleanup_process(proc)
            self._proc = None
            self._remove_config()
            self.stateChanged.emit("unavailable")
            return
        self._timer.start(2500)

    def stop(self):
        self._timer.stop()
        proc = self._proc
        self._proc = None
        if proc is not None:
            self._cleanup_process(proc)
        self._remove_config()
        self._buffer = ""
        self._reported_ok = False

    def _cleanup_process(self, proc):
        try:
            proc.blockSignals(True)
            if proc.state() != QProcess.NotRunning:
                proc.terminate()
                if not proc.waitForFinished(260):
                    proc.kill()
                    proc.waitForFinished(180)
            proc.deleteLater()
        except RuntimeError:
            pass

    def _remove_config(self):
        path = self._config_path
        self._config_path = None
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _on_stdout(self):
        proc = self._proc
        if proc is None:
            return
        try:
            raw = bytes(proc.readAllStandardOutput())
        except RuntimeError:
            return
        self._buffer += raw.decode("ascii", "ignore")
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            vals = []
            for part in line.split(";"):
                part = part.strip()
                if not part:
                    continue
                try:
                    vals.append(max(0.0, min(1.0, float(part) / 100.0)))
                except ValueError:
                    continue
            if len(vals) < self._bars:
                vals.extend([0.0] * (self._bars - len(vals)))
            vals = vals[:self._bars]
            if not self._reported_ok:
                self._reported_ok = True
                self._timer.stop()
                self.stateChanged.emit("ok")
            self.levels.emit(vals)
        if len(self._buffer) > 4096:
            self._buffer = self._buffer[-1024:]

    def _drain_stderr(self):
        proc = self._proc
        if proc is None:
            return
        try:
            proc.readAllStandardError()
        except RuntimeError:
            pass

    def _on_finished(self, code, status):
        proc = self._proc
        if proc is None:
            return
        self._timer.stop()
        self._proc = None
        self._remove_config()
        try:
            proc.deleteLater()
        except RuntimeError:
            pass
        self.stateChanged.emit("unavailable")

    def _on_error(self, error):
        if self._proc is None:
            return
        if error == QProcess.FailedToStart:
            self._timer.stop()
            self._cleanup_process(self._proc)
            self._proc = None
            self._remove_config()
            self.stateChanged.emit("unavailable")

    def _on_timeout(self):
        if not self._reported_ok:
            self.stop()
            self.stateChanged.emit("unavailable")


class GlassAction(QWidget):
    """Compact glass chip used in the expanded view (actions + settings)."""

    clicked = pyqtSignal()

    def __init__(self, text, icon, width=151, height=28, toggle=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(int(width), int(height))
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self._text = text or ""
        self.icon = icon or ""
        self.toggle = bool(toggle)
        self.checked = False
        self.accent = QColor(210, 216, 228)
        self._hover = False
        self._pressed = False
        self._font = QFont(FONT_FAMILY)
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Medium)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_checked(self, checked):
        checked = bool(checked)
        if checked != self.checked:
            self.checked = checked
            self.update()

    def set_label(self, text):
        text = text or ""
        if text != self._text:
            self._text = text
            self.update()

    def set_icon(self, icon):
        icon = icon or ""
        if icon != self.icon:
            self.icon = icon
            self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed:
            self._pressed = False
            if self.rect().contains(event.pos()):
                self.clicked.emit()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(r, 8.0, 8.0)
        ac = self.accent
        g = QLinearGradient(0, 0, 0, self.height())
        top = QColor(40, 41, 47, 216)
        bot = QColor(20, 21, 25, 224)
        if self.checked:
            top = mix_color(top, shade_color(ac, 0.56), 0.72)
            top.setAlpha(220)
            bot = mix_color(bot, shade_color(ac, 0.38), 0.66)
            bot.setAlpha(226)
        elif self._hover:
            top = mix_color(top, ac, 0.24)
            top.setAlpha(226)
            bot = mix_color(bot, ac, 0.16)
            bot.setAlpha(230)
        if self._pressed:
            top = shade_color(top, 0.86)
            bot = shade_color(bot, 0.86)
        g.setColorAt(0.0, top)
        g.setColorAt(1.0, bot)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        rg = QRadialGradient(QPointF(self.width() - 10, 0), 70)
        alpha = 48 if (self._hover or self.checked) else 18
        rg.setColorAt(0.0, with_alpha(ac, alpha))
        rg.setColorAt(1.0, with_alpha(ac, 0))
        p.setBrush(QBrush(rg))
        p.drawRect(r)
        g = QLinearGradient(0, 0, 0, 12)
        g.setColorAt(0.0, col(255, 255, 255, 22))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(0, 0, self.width(), 12))
        p.restore()
        if self.checked or self._hover:
            p.setPen(QPen(with_alpha(ac, 150 if self.checked else 95), 1.05))
        else:
            p.setPen(QPen(col(255, 255, 255, 38), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        icon_color = (with_alpha(mix_color(ac, QColor(255, 255, 255), 0.30), 250)
                      if (self.checked or self._hover)
                      else col(221, 223, 232, 232))
        ix = 18.0
        cy = self.height() / 2.0
        if self.icon:
            paint_icon(p, self.icon, ix, cy, 17.0, icon_color,
                       filled=(self.checked and self.icon == "heart"))
        p.setFont(self._font)
        fm = QFontMetrics(self._font)
        text_left = 31.0 if self.icon else 11.0
        text_right = self.width() - (38.0 if self.toggle else 10.0)
        tr = QRectF(text_left, 0, max(8.0, text_right - text_left), self.height())
        text_color = (col(248, 248, 252, 252) if (self.checked or self._hover)
                      else col(228, 230, 238, 238))
        p.setPen(text_color)
        p.drawText(tr, int(Qt.AlignLeft | Qt.AlignVCenter),
                   fm.elidedText(self._text, Qt.ElideRight, int(tr.width())))

        if self.toggle:
            tw, th = 26.0, 13.0
            tx = self.width() - 10.0 - tw
            ty = (self.height() - th) / 2.0
            tpath = QPainterPath()
            tpath.addRoundedRect(QRectF(tx, ty, tw, th), th / 2.0, th / 2.0)
            if self.checked:
                p.setPen(QPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.2), 160), 1.0))
                p.setBrush(with_alpha(shade_color(ac, 0.62), 190))
            else:
                p.setPen(QPen(col(255, 255, 255, 48), 1.0))
                p.setBrush(col(255, 255, 255, 14))
            p.drawPath(tpath)
            knob_r = 4.6
            kx = tx + tw - 6.6 if self.checked else tx + 6.6
            if self.checked:
                p.setPen(Qt.NoPen)
                p.setBrush(col(250, 250, 254, 248))
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(col(196, 199, 212, 214))
            p.drawEllipse(QPointF(kx, ty + th / 2.0), knob_r, knob_r)
        p.end()


class QuickMenu(QWidget):
    """Glass track-actions menu opened from the three-dot button or right-click."""

    activated = pyqtSignal(str, str, str)   # kind, id, label
    backRequested = pyqtSignal()

    CARD_W = 300.0
    MARGIN = 8.0
    CARD_TOP = 4.0
    BOTTOM_MARGIN = 8.0
    HEADER_H = 27.0
    ROW_H = 30.0
    MAX_VISIBLE = 5
    PAD_BOTTOM = 7.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.hide()
        self.accent = QColor(210, 216, 228)
        self._view = "main"
        self._title = "TRACK ACTIONS"
        self._rows = []
        self._messages = []
        self._hover = -1
        self._scroll = 0
        self._row_rects = []
        self._msg_boxes = []
        self._card_h = 100.0
        self._back_rect = QRectF()
        self._font_header = QFont(FONT_FAMILY)
        self._font_header.setPixelSize(10)
        self._font_header.setWeight(QFont.DemiBold)
        self._font_header.setLetterSpacing(QFont.AbsoluteSpacing, 1.25)
        self._font_row = QFont(FONT_FAMILY)
        self._font_row.setPixelSize(12)
        self._font_row.setWeight(QFont.Normal)
        self._font_row_med = QFont(FONT_FAMILY)
        self._font_row_med.setPixelSize(12)
        self._font_row_med.setWeight(QFont.Medium)
        self._font_msg = QFont(FONT_FAMILY)
        self._font_msg.setPixelSize(11)
        self._font_msg.setWeight(QFont.Normal)
        self.setFixedSize(int(self.CARD_W + 2 * self.MARGIN), 140)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_main(self, rows, messages=None, title="TRACK ACTIONS"):
        self._view = "main"
        self._title = title
        self._rows = list(rows or [])
        self._messages = [m for m in (messages or []) if m]
        self._hover = -1
        self._scroll = 0
        self._recompute()

    def set_playlists(self, rows, messages=None, title="ADD TO PLAYLIST"):
        self._view = "playlists"
        self._title = title
        self._rows = list(rows or [])
        self._messages = [m for m in (messages or []) if m]
        self._hover = -1
        self._scroll = 0
        self._recompute()

    def update_messages(self, messages):
        self._messages = [m for m in (messages or []) if m]
        self._recompute()

    def _card_rect(self):
        return QRectF(self.MARGIN, self.CARD_TOP, self.CARD_W, self._card_h)

    def _recompute(self):
        card = QRectF(self.MARGIN, self.CARD_TOP, self.CARD_W, 50.0)
        inner_x = card.left() + 9.0
        inner_w = card.width() - 18.0
        y = card.top() + self.HEADER_H + 2.0
        self._msg_boxes = []
        fm = QFontMetrics(self._font_msg)
        for msg in self._messages:
            br = fm.boundingRect(QRect(0, 0, int(inner_w), 400),
                                 int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), msg)
            h = max(fm.height(), br.height()) + 4.0
            self._msg_boxes.append((QRectF(inner_x, y, inner_w, h), msg))
            y += h + 3.0
        if self._messages and self._rows:
            y += 2.0
        visible_n = min(len(self._rows), self.MAX_VISIBLE)
        max_scroll = max(0, len(self._rows) - self.MAX_VISIBLE)
        self._scroll = max(0, min(self._scroll, max_scroll))
        self._row_rects = []
        row_x = card.left() + 5.0
        row_w = card.width() - 10.0
        for visual in range(visible_n):
            idx = self._scroll + visual
            self._row_rects.append((idx, QRectF(row_x, y, row_w, self.ROW_H)))
            y += self.ROW_H
        y += self.PAD_BOTTOM
        self._card_h = max(44.0, y - card.top())
        card = self._card_rect()
        back_w = 20.0 if self._view == "playlists" else 0.0
        self._back_rect = QRectF(card.left() + 6.0, card.top() + 4.5, 22.0, 22.0) \
            if self._view == "playlists" else QRectF()
        self.setFixedSize(int(self.CARD_W + 2 * self.MARGIN),
                          int(round(self.CARD_TOP + self._card_h + self.BOTTOM_MARGIN)))
        self.update()

    def _row_at(self, pos):
        for idx, rect in self._row_rects:
            if rect.contains(pos):
                return idx
        return -1

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self._hover = -1
        self.update()

    def mouseMoveEvent(self, event):
        idx = self._row_at(event.pos())
        if idx != self._hover:
            self._hover = idx
            self.update()

    def wheelEvent(self, event):
        if len(self._rows) <= self.MAX_VISIBLE:
            return
        delta = event.angleDelta().y()
        if delta > 0:
            self._scroll = max(0, self._scroll - 1)
        elif delta < 0:
            self._scroll = min(len(self._rows) - self.MAX_VISIBLE, self._scroll + 1)
        else:
            return
        self._hover = -1
        self._recompute()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.pos()
        if self._view == "playlists" and self._back_rect.contains(pos):
            self.backRequested.emit()
            event.accept()
            return
        idx = self._row_at(pos)
        if idx >= 0:
            row = self._rows[idx]
            if not row.get("disabled"):
                self.activated.emit(str(row.get("kind") or ""),
                                    str(row.get("id") or ""),
                                    str(row.get("label") or ""))
            event.accept()
            return
        event.accept()

    def handle_key(self, event):
        if self._view == "playlists" and event.key() in (Qt.Key_Backspace, Qt.Key_Left):
            self.backRequested.emit()
            return True
        return False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        card = self._card_rect()
        path = QPainterPath()
        path.addRoundedRect(card, 10.5, 10.5)
        draw_soft_shadow(p, path, 0.0, 4.5, 8.5, 140, 8)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(31, 32, 36, 252))
        g.setColorAt(0.38, col(22, 23, 26, 253))
        g.setColorAt(1.0, col(14, 14, 17, 253))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        rg = QRadialGradient(QPointF(card.right() - 8, card.top() + 20), 115)
        rg.setColorAt(0.0, with_alpha(self.accent, 34))
        rg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setBrush(QBrush(rg))
        p.drawPath(path)
        g = QLinearGradient(0, card.top(), 0, card.top() + 36)
        g.setColorAt(0.0, col(255, 255, 255, 24))
        g.setColorAt(0.4, col(255, 255, 255, 6))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(card.left(), card.top(), card.width(), 36))

        header_y = card.top() + 8.0
        p.setFont(self._font_header)
        fmh = QFontMetrics(self._font_header)
        title_x = card.left() + 12.0
        if self._view == "playlists":
            p.setPen(col(228, 230, 238, 225))
            paint_icon(p, "back", self._back_rect.center().x(),
                       self._back_rect.center().y(), 17.5, col(236, 237, 244, 242))
            title_x = card.left() + 34.0
        p.setPen(with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.42), 222))
        p.drawText(QRectF(title_x, header_y, card.width() - (title_x - card.left()) - 12.0, 16.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), self._title)
        # Hairline under the header
        hy = card.top() + self.HEADER_H
        hg = QLinearGradient(card.left() + 8.0, 0, card.right() - 8.0, 0)
        hg.setColorAt(0.0, with_alpha(self.accent, 0))
        hg.setColorAt(0.25, with_alpha(self.accent, 92))
        hg.setColorAt(0.75, with_alpha(self.accent, 52))
        hg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setPen(QPen(QBrush(hg), 1.0))
        p.drawLine(QPointF(card.left() + 8.0, hy), QPointF(card.right() - 8.0, hy))

        p.setFont(self._font_msg)
        p.setPen(col(202, 204, 214, 232))
        for box, msg in self._msg_boxes:
            p.drawText(box, int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), msg)

        for idx, rect in self._row_rects:
            row = self._rows[idx]
            kind = row.get("kind") or ""
            hovered = (idx == self._hover)
            disabled = bool(row.get("disabled"))
            if hovered and not disabled:
                rp = QPainterPath()
                rp.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
                p.setPen(QPen(with_alpha(self.accent, 96), 1.0))
                p.setBrush(with_alpha(self.accent, 32))
                p.drawPath(rp)
            if disabled:
                text_color = col(142, 144, 155, 214)
                icon_color = col(132, 134, 146, 196)
            elif hovered:
                text_color = col(252, 252, 255, 252)
                icon_color = with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.25), 250)
            else:
                text_color = col(236, 237, 243, 244)
                icon_color = col(216, 218, 228, 238)
            icon = row.get("icon") or "note"
            ix = card.left() + 19.0
            cy = rect.center().y()
            if icon == "heart":
                paint_icon(p, "heart", ix, cy, 18.0, icon_color,
                           filled=bool(row.get("heart_filled")))
            elif icon in ("spotify", "plus", "lyrics", "retry", "computer",
                          "speaker", "phone", "bars", "external"):
                paint_icon(p, icon, ix, cy, 17.5 if icon != "heart" else 18.0, icon_color)
            else:
                paint_icon(p, "note", ix, cy, 17.0, icon_color)
            p.setFont(self._font_row_med if hovered and not disabled else self._font_row)
            fm = QFontMetrics(p.font())
            lr = QRectF(card.left() + 39.0, rect.top(),
                        card.right() - 12.0 - (card.left() + 39.0), rect.height())
            p.setPen(text_color)
            p.drawText(lr, int(Qt.AlignLeft | Qt.AlignVCenter),
                       fm.elidedText(row.get("label") or "", Qt.ElideRight, int(lr.width())))

        # Scrollbar indicator
        if len(self._rows) > self.MAX_VISIBLE and self._row_rects:
            track_x = card.right() - 4.0
            first = self._row_rects[0][1]
            last = self._row_rects[-1][1]
            top = first.top() + 3.0
            th = max(10.0, last.bottom() - first.top() - 6.0)
            total = float(len(self._rows))
            thumb_h = max(12.0, th * self.MAX_VISIBLE / total)
            max_scroll = max(1, len(self._rows) - self.MAX_VISIBLE)
            thumb_top = top + (th - thumb_h) * (self._scroll / max_scroll)
            p.setPen(Qt.NoPen)
            p.setBrush(col(255, 255, 255, 22))
            p.drawRoundedRect(QRectF(track_x, top, 2.0, th), 1.0, 1.0)
            p.setBrush(with_alpha(self.accent, 136))
            p.drawRoundedRect(QRectF(track_x, thumb_top, 2.0, thumb_h), 1.0, 1.0)
        p.restore()

        # Bevel rim
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 86))
        g.setColorAt(0.14, col(198, 201, 212, 48))
        g.setColorAt(0.62, col(140, 142, 154, 36))
        g.setColorAt(0.9, with_alpha(self.accent, 54))
        g.setColorAt(1.0, with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.2), 88))
        p.setPen(QPen(QBrush(g), 2.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 146))
        g.setColorAt(0.3, col(255, 255, 255, 210))
        g.setColorAt(0.72, col(218, 220, 230, 154))
        g.setColorAt(1.0, col(255, 255, 255, 52))
        p.setPen(QPen(QBrush(g), 1.25, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(card.left() + 1.6, card.top() + 10.0),
                   QPointF(card.left() + 1.6, card.bottom() - 10.0))
        p.end()


class DeviceMenu(QWidget):
    """Spotify Connect device list + explicit Open Spotify footer."""

    deviceChosen = pyqtSignal(str, str)
    openSpotifyRequested = pyqtSignal()
    refreshRequested = pyqtSignal()
    connectRequested = pyqtSignal()

    CARD_W = 288.0
    MARGIN = 8.0
    CARD_TOP = 4.0
    BOTTOM_MARGIN = 8.0
    HEADER_H = 28.0
    MAX_VISIBLE = 4
    FOOTER_H = 30.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.hide()
        self.accent = QColor(210, 216, 228)
        self._rows = []
        self._messages = []
        self._loading = False
        self._hover_row = -1
        self._hover_refresh = False
        self._hover_footer = False
        self._scroll = 0
        self._row_rects = []
        self._msg_boxes = []
        self._card_h = 90.0
        self._refresh_rect = QRectF()
        self._footer_rect = QRectF()
        self._font_header = QFont(FONT_FAMILY)
        self._font_header.setPixelSize(10)
        self._font_header.setWeight(QFont.DemiBold)
        self._font_header.setLetterSpacing(QFont.AbsoluteSpacing, 1.25)
        self._font_name = QFont(FONT_FAMILY)
        self._font_name.setPixelSize(12)
        self._font_name.setWeight(QFont.Medium)
        self._font_sub = QFont(FONT_FAMILY)
        self._font_sub.setPixelSize(10)
        self._font_sub.setWeight(QFont.Normal)
        self._font_msg = QFont(FONT_FAMILY)
        self._font_msg.setPixelSize(11)
        self._font_msg.setWeight(QFont.Normal)
        self._font_footer = QFont(FONT_FAMILY)
        self._font_footer.setPixelSize(12)
        self._font_footer.setWeight(QFont.Medium)
        self.setFixedSize(int(self.CARD_W + 2 * self.MARGIN), 160)

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def set_content(self, rows, messages=None, loading=False):
        self._rows = list(rows or [])
        self._messages = [m for m in (messages or []) if m]
        self._loading = bool(loading)
        self._hover_row = -1
        self._scroll = min(self._scroll, max(0, len(self._rows) - self.MAX_VISIBLE))
        self._recompute()

    def _card_rect(self):
        return QRectF(self.MARGIN, self.CARD_TOP, self.CARD_W, self._card_h)

    def _recompute(self):
        card = QRectF(self.MARGIN, self.CARD_TOP, self.CARD_W, 60.0)
        inner_x = card.left() + 10.0
        inner_w = card.width() - 20.0
        y = card.top() + self.HEADER_H + 3.0
        self._msg_boxes = []
        fm = QFontMetrics(self._font_msg)
        for msg in self._messages:
            br = fm.boundingRect(QRect(0, 0, int(inner_w), 400),
                                 int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), msg)
            h = max(fm.height(), br.height()) + 4.0
            self._msg_boxes.append((QRectF(inner_x, y, inner_w, h), msg))
            y += h + 3.0
        if self._messages and self._rows:
            y += 2.0
        visible = min(len(self._rows), self.MAX_VISIBLE)
        self._scroll = max(0, min(self._scroll, max(0, len(self._rows) - self.MAX_VISIBLE)))
        self._row_rects = []
        for visual in range(visible):
            idx = self._scroll + visual
            row = self._rows[idx]
            rh = 32.0 if row.get("kind") == "connect" else 40.0
            self._row_rects.append((idx, QRectF(card.left() + 5.0, y,
                                                card.width() - 10.0, rh)))
            y += rh
        if not self._rows and not self._messages:
            y += 8.0
        y += 7.0
        self._footer_rect = QRectF(card.left() + 5.0, y, card.width() - 10.0, self.FOOTER_H - 3.0)
        y += self.FOOTER_H
        self._card_h = max(64.0, y - card.top())
        card = self._card_rect()
        self._refresh_rect = QRectF(card.right() - 30.0, card.top() + 4.0, 22.0, 22.0)
        self.setFixedSize(int(self.CARD_W + 2 * self.MARGIN),
                          int(round(self.CARD_TOP + self._card_h + self.BOTTOM_MARGIN)))
        self.update()

    def _row_at(self, pos):
        for idx, rect in self._row_rects:
            if rect.contains(pos):
                return idx
        return -1

    def leaveEvent(self, event):
        self._hover_row = -1
        self._hover_refresh = False
        self._hover_footer = False
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.pos()
        row = self._row_at(pos)
        hr = self._refresh_rect.contains(pos)
        hf = self._footer_rect.contains(pos)
        if (row, hr, hf) != (self._hover_row, self._hover_refresh, self._hover_footer):
            self._hover_row, self._hover_refresh, self._hover_footer = row, hr, hf
            self.update()

    def wheelEvent(self, event):
        if len(self._rows) <= self.MAX_VISIBLE:
            return
        delta = event.angleDelta().y()
        if delta > 0:
            self._scroll = max(0, self._scroll - 1)
        elif delta < 0:
            self._scroll = min(len(self._rows) - self.MAX_VISIBLE, self._scroll + 1)
        else:
            return
        self._hover_row = -1
        self._recompute()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.pos()
        if self._refresh_rect.contains(pos):
            self.refreshRequested.emit()
            event.accept()
            return
        if self._footer_rect.contains(pos):
            self.openSpotifyRequested.emit()
            event.accept()
            return
        idx = self._row_at(pos)
        if idx >= 0:
            row = self._rows[idx]
            if row.get("kind") == "connect":
                self.connectRequested.emit()
            elif row.get("kind") == "device":
                if not row.get("restricted"):
                    self.deviceChosen.emit(str(row.get("id") or ""),
                                           str(row.get("name") or ""))
            event.accept()
            return
        event.accept()

    def _device_icon(self, dtype):
        t = (dtype or "").lower()
        if "computer" in t:
            return "computer"
        if "speaker" in t or "tv" in t or "cast" in t:
            return "speaker"
        if "smartphone" in t or "tablet" in t:
            return "phone"
        return "speaker"

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        card = self._card_rect()
        path = QPainterPath()
        path.addRoundedRect(card, 10.5, 10.5)
        draw_soft_shadow(p, path, 0.0, 4.5, 8.5, 140, 8)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(31, 32, 36, 252))
        g.setColorAt(0.38, col(22, 23, 26, 253))
        g.setColorAt(1.0, col(14, 14, 17, 253))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        rg = QRadialGradient(QPointF(card.right() - 8, card.top() + 20), 120)
        rg.setColorAt(0.0, with_alpha(self.accent, 34))
        rg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setBrush(QBrush(rg))
        p.drawPath(path)
        g = QLinearGradient(0, card.top(), 0, card.top() + 36)
        g.setColorAt(0.0, col(255, 255, 255, 24))
        g.setColorAt(0.4, col(255, 255, 255, 6))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(card.left(), card.top(), card.width(), 36))

        p.setFont(self._font_header)
        p.setPen(with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.42), 222))
        p.drawText(QRectF(card.left() + 12.0, card.top() + 8.0,
                          card.width() - 52.0, 16.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), "SPOTIFY CONNECT")
        if self._hover_refresh:
            p.setPen(QPen(with_alpha(self.accent, 100), 1.0))
            p.setBrush(with_alpha(self.accent, 28))
            p.drawRoundedRect(self._refresh_rect.adjusted(1.5, 1.5, -1.5, -1.5), 6.0, 6.0)
        paint_icon(p, "retry", self._refresh_rect.center().x(),
                   self._refresh_rect.center().y(), 16.5,
                   with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.3), 238)
                   if self._hover_refresh else col(212, 214, 224, 226))
        hy = card.top() + self.HEADER_H
        hg = QLinearGradient(card.left() + 8.0, 0, card.right() - 8.0, 0)
        hg.setColorAt(0.0, with_alpha(self.accent, 0))
        hg.setColorAt(0.25, with_alpha(self.accent, 92))
        hg.setColorAt(0.75, with_alpha(self.accent, 52))
        hg.setColorAt(1.0, with_alpha(self.accent, 0))
        p.setPen(QPen(QBrush(hg), 1.0))
        p.drawLine(QPointF(card.left() + 8.0, hy), QPointF(card.right() - 8.0, hy))

        p.setFont(self._font_msg)
        p.setPen(col(202, 204, 214, 232))
        for box, msg in self._msg_boxes:
            p.drawText(box, int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), msg)

        for idx, rect in self._row_rects:
            row = self._rows[idx]
            kind = row.get("kind")
            hovered = (idx == self._hover_row)
            if hovered and kind == "device" and not row.get("restricted"):
                rp = QPainterPath()
                rp.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
                p.setPen(QPen(with_alpha(self.accent, 90), 1.0))
                p.setBrush(with_alpha(self.accent, 28))
                p.drawPath(rp)
            elif hovered and kind == "connect":
                rp = QPainterPath()
                rp.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
                p.setPen(QPen(with_alpha(self.accent, 76), 1.0))
                p.setBrush(with_alpha(self.accent, 24))
                p.drawPath(rp)
            cy = rect.center().y()
            if kind == "connect":
                icon_color = with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.25), 240) \
                    if hovered else col(218, 220, 230, 236)
                paint_icon(p, "spotify", card.left() + 20.0, cy, 17.5, icon_color)
                p.setFont(self._font_name)
                p.setPen(col(244, 244, 249, 246))
                p.drawText(QRectF(card.left() + 39.0, rect.top(),
                                  card.width() - 52.0, rect.height()),
                           int(Qt.AlignLeft | Qt.AlignVCenter), row.get("label") or "Connect Spotify…")
                continue
            dtype = row.get("type") or "Device"
            restricted = bool(row.get("restricted"))
            active = bool(row.get("active"))
            name_color = col(142, 144, 155, 214) if restricted else col(240, 241, 247, 246)
            icon_color = (col(138, 140, 152, 204) if restricted else
                          (with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.25), 248)
                           if hovered else col(218, 220, 230, 236)))
            paint_icon(p, self._device_icon(dtype), card.left() + 20.0, cy, 18.5, icon_color)
            p.setFont(self._font_name)
            p.setPen(name_color)
            nm_rect = QRectF(card.left() + 40.0, rect.top() + 3.0,
                             card.width() - 78.0, 19.0)
            p.drawText(nm_rect, int(Qt.AlignLeft | Qt.AlignVCenter),
                       QFontMetrics(self._font_name).elidedText(
                           row.get("name") or "Unknown device", Qt.ElideRight,
                           int(nm_rect.width())))
            sub = dtype
            if restricted:
                sub += " · restricted"
            elif active:
                sub += " · active"
            p.setFont(self._font_sub)
            p.setPen(with_alpha(self.accent, 220) if active and not restricted
                     else col(155, 157, 170, 220))
            p.drawText(QRectF(card.left() + 40.0, rect.top() + 20.0,
                              card.width() - 72.0, 15.0),
                       int(Qt.AlignLeft | Qt.AlignVCenter), sub)
            if active:
                p.setPen(Qt.NoPen)
                p.setBrush(with_alpha(self.accent, 228))
                p.drawEllipse(QPointF(card.right() - 16.0, cy), 3.1, 3.1)
            elif self._loading and not row.get("active"):
                pass

        # Footer: explicit Open Spotify path remains reachable from the device icon.
        fy = self._footer_rect.top() - 2.0
        p.setPen(QPen(col(255, 255, 255, 24), 1.0))
        p.drawLine(QPointF(card.left() + 8.0, fy), QPointF(card.right() - 8.0, fy))
        if self._hover_footer:
            fp = QPainterPath()
            fp.addRoundedRect(self._footer_rect, 7.0, 7.0)
            p.setPen(QPen(with_alpha(self.accent, 86), 1.0))
            p.setBrush(with_alpha(self.accent, 28))
            p.drawPath(fp)
        p.setFont(self._font_footer)
        p.setPen(col(246, 246, 250, 246) if self._hover_footer
                 else col(230, 231, 239, 240))
        p.drawText(QRectF(card.left() + 40.0, self._footer_rect.top(),
                          card.width() - 78.0, self._footer_rect.height()),
                   int(Qt.AlignLeft | Qt.AlignVCenter), "Open Spotify app")
        paint_icon(p, "spotify", card.left() + 20.0, self._footer_rect.center().y(),
                   17.5, col(234, 236, 244, 242) if self._hover_footer
                   else col(208, 210, 222, 232))
        paint_icon(p, "external", card.right() - 20.0, self._footer_rect.center().y(),
                   16.5, col(228, 230, 240, 236) if self._hover_footer
                   else col(186, 188, 202, 218))

        if len(self._rows) > self.MAX_VISIBLE and self._row_rects:
            track_x = card.right() - 4.0
            first = self._row_rects[0][1]
            last = self._row_rects[-1][1]
            top = first.top() + 3.0
            th = max(10.0, last.bottom() - first.top() - 6.0)
            total = float(len(self._rows))
            thumb_h = max(12.0, th * self.MAX_VISIBLE / total)
            max_scroll = max(1, len(self._rows) - self.MAX_VISIBLE)
            thumb_top = top + (th - thumb_h) * (self._scroll / max_scroll)
            p.setPen(Qt.NoPen)
            p.setBrush(col(255, 255, 255, 22))
            p.drawRoundedRect(QRectF(track_x, top, 2.0, th), 1.0, 1.0)
            p.setBrush(with_alpha(self.accent, 136))
            p.drawRoundedRect(QRectF(track_x, thumb_top, 2.0, thumb_h), 1.0, 1.0)
        p.restore()

        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 86))
        g.setColorAt(0.14, col(198, 201, 212, 48))
        g.setColorAt(0.62, col(140, 142, 154, 36))
        g.setColorAt(0.9, with_alpha(self.accent, 54))
        g.setColorAt(1.0, with_alpha(mix_color(self.accent, QColor(255, 255, 255), 0.2), 88))
        p.setPen(QPen(QBrush(g), 2.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 146))
        g.setColorAt(0.3, col(255, 255, 255, 210))
        g.setColorAt(0.72, col(218, 220, 230, 154))
        g.setColorAt(1.0, col(255, 255, 255, 52))
        p.setPen(QPen(QBrush(g), 1.25, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(card.left() + 1.6, card.top() + 10.0),
                   QPointF(card.left() + 1.6, card.bottom() - 10.0))
        p.end()


class TextInputDialog(QDialog):
    """Small dark glass dialog used to name a new private playlist."""

    def __init__(self, parent, title, message, placeholder="Playlist name",
                 confirm_label="Create playlist"):
        super().__init__(parent)
        self._value = ""
        self.setWindowTitle(title)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setModal(True)
        self.setMinimumWidth(430)
        accent = QColor(getattr(parent, "accent", QColor(210, 216, 228)))
        pr, pg, pb = accent.red(), accent.green(), accent.blue()
        self.setStyleSheet("""
            QDialog { background-color: #111216; }
            QLabel { color: #d4d5dc; font-size: 12px; background: transparent; }
            QLabel#title { color: #f3f3f6; font-size: 16px; font-weight: 600; }
            QLabel#small { color: #9294a0; font-size: 11px; }
            QLabel#error { color: #f0b6b6; font-size: 11px; }
            QLineEdit { background: rgba(255,255,255,12); border: 1px solid rgba(255,255,255,38);
                        border-radius: 7px; padding: 7px 9px; color: #f0f0f3;
                        selection-background-color: rgba(%d,%d,%d,150); }
            QLineEdit:focus { border-color: rgba(%d,%d,%d,170); }
            QPushButton { background: rgba(255,255,255,14); border: 1px solid rgba(255,255,255,36);
                          border-radius: 8px; padding: 7px 14px; color: #ececef; }
            QPushButton:hover { background: rgba(255,255,255,26); border-color: rgba(255,255,255,72); }
            QPushButton#primary { background: rgba(%d,%d,%d,68); border-color: rgba(%d,%d,%d,154);
                                  color: #fff4f5; }
            QPushButton#primary:hover { background: rgba(%d,%d,%d,102); }
        """ % (pr, pg, pb, pr, pg, pb, pr, pg, pb, pr, pg, pb, pr, pg, pb))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        lbl = QLabel(title)
        lbl.setObjectName("title")
        layout.addWidget(lbl)
        msg = QLabel(message)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setMaxLength(100)
        layout.addWidget(self.edit)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.hide()
        layout.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        ok = QPushButton(confirm_label)
        ok.setObjectName("primary")
        row.addWidget(cancel)
        row.addWidget(ok)
        layout.addLayout(row)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._try_accept)
        self.edit.returnPressed.connect(self._try_accept)
        self.edit.setFocus()

    def _try_accept(self):
        value = self.edit.text().strip()
        if not value:
            self.error.setText("Enter a playlist name.")
            self.error.show()
            return
        if len(value) > 100:
            self.error.setText("Playlist names can be at most 100 characters.")
            self.error.show()
            return
        self._value = value
        self.accept()

    def value(self):
        return self._value


class AuthBridge(QObject):
    urlReady = pyqtSignal(str, str)
    statusChanged = pyqtSignal(str)
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)


class AuthDialog(QDialog):
    """Small dark dialog for connecting / disconnecting Spotify Web API access."""

    def __init__(self, hud, reason=""):
        super().__init__(hud)
        self.hud = hud
        self.client = hud.client
        self.auth = hud.auth
        self._reason = (reason or "").strip()
        self._bridge = None
        self._cancel_event = None
        self._running = False
        self._url = ""
        self.setWindowTitle("Spotify Account — Wubby")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setModal(True)
        self.setMinimumWidth(500)
        accent = QColor(getattr(hud, "accent", QColor(210, 216, 228)))
        pr, pg, pb = accent.red(), accent.green(), accent.blue()
        self.setStyleSheet("""
            QDialog { background-color: #111216; }
            QLabel { color: #d4d5dc; font-size: 12px; background: transparent; }
            QLabel#title { color: #f3f3f6; font-size: 16px; font-weight: 600; }
            QLabel#small { color: #9294a0; font-size: 11px; }
            QLabel#warn { color: #f0c9a8; font-size: 11px; }
            QLabel#status { color: #e3a2a8; font-size: 11px; }
            QLineEdit { background: rgba(255,255,255,12); border: 1px solid rgba(255,255,255,38);
                        border-radius: 7px; padding: 6px 8px; color: #f0f0f3;
                        selection-background-color: rgba(%d,%d,%d,150); }
            QPushButton { background: rgba(255,255,255,14); border: 1px solid rgba(255,255,255,36);
                          border-radius: 8px; padding: 7px 14px; color: #ececef; }
            QPushButton:hover { background: rgba(255,255,255,26); border-color: rgba(255,255,255,72); }
            QPushButton:disabled { color: #777884; background: rgba(255,255,255,6); }
            QPushButton#primary { background: rgba(%d,%d,%d,64); border-color: rgba(%d,%d,%d,152);
                                  color: #fff4f5; }
            QPushButton#primary:hover { background: rgba(%d,%d,%d,98); }
        """ % (pr, pg, pb, pr, pg, pb, pr, pg, pb, pr, pg, pb))
        self._build_ui()
        self._apply_reason_hint()

    def _clear_layout(self):
        layout = self.layout()
        if layout is not None:
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
        else:
            layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        return layout

    def _build_ui(self):
        layout = self._clear_layout()
        if self.auth.is_connected():
            user = self.auth.user or {}
            name = user.get("display_name") or user.get("id") or "Spotify user"
            title = QLabel("Spotify account connected")
            title.setObjectName("title")
            layout.addWidget(title)
            who = QLabel("Signed in as %s" % name)
            who.setTextFormat(Qt.PlainText)
            layout.addWidget(who)
            product = user.get("product") or ""
            if product:
                sub = QLabel("Subscription: %s" % product.capitalize())
                sub.setObjectName("small")
                layout.addWidget(sub)
            scope_text = QLabel(
                "Access: playlists, playback source, Liked Songs, playlist editing "
                "and Connect device switching. Credentials are stored in %s with "
                "owner-only permissions." % AUTH_FILE
            )
            scope_text.setObjectName("small")
            scope_text.setWordWrap(True)
            layout.addWidget(scope_text)
            missing = self.auth.missing_scopes(SCOPES.split())
            self.missing_btn = None
            if missing:
                missing_friendly = []
                for scope in ("playlist-modify-private", "playlist-modify-public",
                              "user-modify-playback-state", "user-library-modify"):
                    if scope in missing:
                        label = SCOPE_LABELS.get(scope, scope)
                        if label not in missing_friendly:
                            missing_friendly.append(label)
                warn = QLabel(
                    "Additional permissions are not granted yet: %s. "
                    "Click Reconnect to approve them once in Spotify; the current "
                    "connection stays active until you approve."
                    % ", ".join(missing_friendly or missing)
                )
                warn.setObjectName("warn")
                warn.setWordWrap(True)
                layout.addWidget(warn)
            self.status = QLabel("")
            self.status.setObjectName("status")
            self.status.setWordWrap(True)
            self.status.hide()
            layout.addWidget(self.status)
            row = QHBoxLayout()
            row.addStretch()
            reconnect = QPushButton(
                "Reconnect to grant access" if missing else "Reconnect"
            )
            reconnect.setObjectName("primary")
            self.reconnect_btn = reconnect
            disconnect = QPushButton("Disconnect")
            close = QPushButton("Close")
            row.addWidget(disconnect)
            row.addWidget(reconnect)
            row.addWidget(close)
            layout.addLayout(row)
            reconnect.clicked.connect(self._on_reconnect)
            disconnect.clicked.connect(self._on_disconnect)
            close.clicked.connect(self.reject)
            if not self.auth.client_id:
                reconnect.setEnabled(False)
        else:
            title = QLabel("Connect Spotify")
            title.setObjectName("title")
            layout.addWidget(title)
            intro = QLabel(
                "Real playlists, the actual playback source, Liked Songs, playlist "
                "editing and Connect device switching use Spotify's official Web API. "
                "You need a free Spotify Developer app; no client secret is used, "
                "and credentials stay on this computer with owner-only permissions."
            )
            intro.setWordWrap(True)
            layout.addWidget(intro)
            steps = QLabel(
                "1. Open the Spotify Developer Dashboard and create an app.\n"
                "2. In the app settings, add this Redirect URI:\n"
                "    http://127.0.0.1:%d%s\n"
                "3. Paste the app's Client ID below and click Connect."
                % (REDIRECT_PORT, REDIRECT_PATH)
            )
            steps.setObjectName("small")
            steps.setWordWrap(True)
            steps.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(steps)
            dash = QPushButton("Open Developer Dashboard")
            dash.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DASHBOARD_URL)))
            layout.addWidget(dash, 0, Qt.AlignLeft)
            cid_label = QLabel("Client ID")
            cid_label.setObjectName("small")
            layout.addWidget(cid_label)
            self.client_edit = QLineEdit()
            self.client_edit.setPlaceholderText("Paste your app's Client ID")
            self.client_edit.setText(os.environ.get(CLIENT_ID_ENV, "").strip()
                                     or self.auth.client_id)
            layout.addWidget(self.client_edit)
            self.url_edit = QLineEdit()
            self.url_edit.setReadOnly(True)
            self.url_edit.hide()
            layout.addWidget(self.url_edit)
            self.open_browser_btn = QPushButton("Open authorization page again")
            self.open_browser_btn.hide()
            self.open_browser_btn.clicked.connect(self._open_url)
            layout.addWidget(self.open_browser_btn, 0, Qt.AlignLeft)
            self.status = QLabel("")
            self.status.setObjectName("status")
            self.status.setWordWrap(True)
            self.status.hide()
            layout.addWidget(self.status)
            row = QHBoxLayout()
            row.addStretch()
            cancel = QPushButton("Cancel")
            self.connect_btn = QPushButton("Connect")
            self.connect_btn.setObjectName("primary")
            row.addWidget(cancel)
            row.addWidget(self.connect_btn)
            layout.addLayout(row)
            self.connect_btn.clicked.connect(self._on_connect)
            cancel.clicked.connect(self.reject)
            self.client_edit.returnPressed.connect(self._on_connect)

    def _apply_reason_hint(self):
        if not self._reason:
            return
        if hasattr(self, "status") and self.status is not None:
            current = self.status.text().strip()
            self._set_status(self._reason if not current or not self.status.isVisible()
                             else current + "\n" + self._reason)

    def _set_status(self, text):
        if text:
            self.status.setText(text)
            self.status.show()
        else:
            self.status.hide()

    def _open_url(self):
        if self._url:
            QDesktopServices.openUrl(QUrl(self._url))

    def _on_connect(self):
        if self._running:
            return
        client_id = self.client_edit.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", client_id):
            self._set_status("That doesn't look like a valid Spotify Client ID.")
            return
        self.client_edit.setEnabled(False)
        self.connect_btn.setEnabled(False)
        self._set_status("Opening browser for Spotify authorization…")
        self._start_login(client_id)

    def _on_reconnect(self):
        if self._running or not self.auth.client_id:
            return
        self.status.show()
        self.status.setText("Opening browser for Spotify authorization…")
        self.reconnect_btn.setEnabled(False)
        self._start_login(self.auth.client_id)

    def _start_login(self, client_id):
        self._running = True
        self._cancel_event = threading.Event()
        bridge = AuthBridge(self)
        self._bridge = bridge
        bridge.urlReady.connect(self._on_url_ready)
        bridge.statusChanged.connect(self._set_status)
        bridge.finished.connect(self._on_login_finished)
        bridge.failed.connect(self._on_login_failed)
        cancel_event = self._cancel_event

        def work():
            try:
                user = self.client.authorize(
                    client_id, open_browser=True,
                    on_url=lambda u, r: bridge.urlReady.emit(u, r),
                    on_status=lambda m: bridge.statusChanged.emit(m),
                    cancel_event=cancel_event,
                )
                bridge.finished.emit(user)
            except SpotifyError as exc:
                bridge.failed.emit(str(exc))
            except Exception:
                bridge.failed.emit("Unexpected error while authorizing Spotify")

        threading.Thread(target=work, daemon=True).start()

    def _on_url_ready(self, url, redirect):
        self._url = url
        self.url_edit.setText(url)
        self.url_edit.show()
        self.open_browser_btn.show()

    def _on_login_finished(self, user):
        self._running = False
        self.accept()

    def _on_login_failed(self, message):
        self._running = False
        self._cancel_event = None
        self._set_status(message)
        if self.auth.is_connected():
            self.reconnect_btn.setEnabled(True)
        else:
            self.connect_btn.setEnabled(True)
            self.client_edit.setEnabled(True)

    def _on_disconnect(self):
        self.auth.disconnect()
        self.accept()

    def reject(self):
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._cancel_event = None
        super().reject()


class Worker(QObject):
    ok = pyqtSignal(object)
    err = pyqtSignal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            result = self._fn()
        except SpotifyError as exc:
            message = str(exc)
            try:
                self.err.emit(message)
            except RuntimeError:
                pass
            return
        except Exception as exc:
            message = "Unexpected error (%s)" % type(exc).__name__
            try:
                self.err.emit(message)
            except RuntimeError:
                pass
            return
        try:
            self.ok.emit(result)
        except RuntimeError:
            pass


def spawn_worker(parent, fn, on_ok=None, on_err=None):
    worker = Worker(fn, parent)
    if on_ok is not None:
        worker.ok.connect(on_ok)
    if on_err is not None:
        worker.err.connect(on_err)
    worker.ok.connect(worker.deleteLater)
    worker.err.connect(worker.deleteLater)
    worker.start()
    return worker


# ---------------------------------------------------------------------------
# Main HUD widget
# ---------------------------------------------------------------------------
FMT = "|||".join([
    "{{status}}", "{{title}}", "{{artist}}", "{{album}}",
    "{{mpris:artUrl}}", "{{position}}", "{{mpris:length}}",
    "{{shuffle}}", "{{loop}}", "{{volume}}",
    "{{mpris:trackid}}", "{{xesam:url}}",
])


def _parse_bool(value):
    return str(value or "").strip().lower() in ("true", "1", "yes", "on")


def _format_time(us):
    try:
        total = max(0, int(float(us) // 1_000_000))
    except (TypeError, ValueError):
        total = 0
    return "%d:%02d" % (total // 60, total % 60)


def _playlist_id_from_uri(uri):
    if not uri:
        return None
    if uri.startswith("spotify:playlist:"):
        return uri.rsplit(":", 1)[-1] or None
    if ":playlist:" in uri:
        return uri.rsplit(":", 1)[-1] or None
    return None


def _track_id_from(trackid, xesam):
    xesam = (xesam or "").strip()
    if xesam.startswith("spotify:track:"):
        tid = xesam.split(":", 2)[2].strip()
        if tid:
            return tid
    trackid = (trackid or "").strip()
    marker = "/track/"
    if marker in trackid:
        tid = trackid.split(marker, 1)[1].strip("/")
        if tid:
            return tid
    match = re.search(r"spotify:track:([A-Za-z0-9]+)", trackid)
    if match:
        return match.group(1)
    return None


class HUD(QWidget):
    def __init__(self, start_hidden=False):
        super().__init__()

        self.setWindowTitle(TITLE)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(WINDOW_W, WINDOW_H)

        # Optional Spotify Web API integration
        self.auth = SpotifyAuth(AUTH_FILE)
        self.client = SpotifyClient(self.auth)

        # Display state
        self.track_title = "Starting Spotify…"
        self.artist_text = "CONNECTING TO PLAYER"
        self.album_text = "PLEASE WAIT"
        self.playing = False
        self.shuffle = False
        self.loop = "None"
        self.volume = 1.0
        self._vol_before_mute = 0.7
        self.length_us = 0
        self.pos_us = 0
        self._pos_stamp = time.monotonic()
        self._current_text = "0:00"
        self._duration_text = "0:00"
        self._seek_preview_text = None
        self._seek_settle_until = 0.0
        self._vol_settle_until = 0.0
        self._last_vol_cmd = 0.0
        self._pending_vol = None
        self.track_id = None
        self.art_url = ""
        self._art_reply = None
        self._media_sig = None
        self._item_is_episode = False
        self._item_is_local = False

        # Album-art theme state (neutral fallback until artwork is extracted)
        self._panel_h = PANEL_H
        self._display_palette = neutral_palette()
        self._theme_from = neutral_palette()
        self._theme_to = neutral_palette()
        self._theme_to_blur = None
        self._blur_pixmap = None
        self._theme_cache = {}
        self.accent = QColor(self._display_palette["primary"])
        self._bg = None
        self._bg_old = None
        self._bg_new = None
        self._bg_blend = 1.0
        self._theme_started = 0.0
        self._theme_duration = 0.65

        # Expanded / lyrics state
        self.expanded = False
        self.lyrics_enabled = False
        self._lyrics_state = "idle"
        self._lyrics_lines = []
        self._lyrics_plain = []
        self._lyrics_message = ""
        self._lyrics_key = None
        self._lyrics_source = ""
        self._lyrics_gen = 0
        self._lyrics_scroll = 0
        self._lyrics_active_idx = -999
        self._lyrics_cache = {}
        self._lyrics_body_rect = QRectF()
        self._lyrics_scroll_max = 0
        self.visualizer_enabled = True

        # Spotify Web API state
        self.playlists = None
        self.liked_uri = None
        self.playlists_state = "idle"
        self.playlists_error = ""
        self.playlists_loaded_at = 0.0
        self._playlists_gen = 0
        self._ctx_gen = 0
        self._ctx_inflight = False
        self._ctx_last_attempt = 0.0
        self._like_gen = 0
        self.liked = False
        self.liked_track_id = None
        self._like_known = False
        self._like_busy = False
        self._like_last_attempt = 0.0
        self._playlist_busy = False
        self._pending_reauth = None
        self._device_transfer_pending = None
        self._devices = None
        self.devices_state = "idle"
        self.devices_error = ""
        self._devices_gen = 0
        self._cava_feed = None
        self._cava_ok = False
        self._cava_latest = None
        self._cava_last_at = 0.0
        self._cava_retry_after = 0.0
        self._viz_phase = 0.0
        self._viz_levels = [0.0] * Visualizer.BARS
        self._quick_anchor = ("button", None)
        self._filter_installed = False
        self._name_fetching = set()
        self.source_label = "Playing from Spotify"
        self.source_kind = None
        self.source_uri = None
        self.source_name = ""
        self.source_playlist_id = None
        self._optimistic_source_until = 0.0
        # Native window policy: Spotify stays hidden unless Open Spotify is used
        self._native_exposed = False
        self._pending_start_action = None
        self._focus_restore_until = 0.0
        # Locally learned playlist recency (most recent first)
        self._recent_playlists = []
        self._last_context_key = None
        self._load_playlist_state()

        # Fonts for the info block and time labels
        self._font_title = QFont(FONT_FAMILY)
        self._font_title.setPixelSize(18)
        self._font_title.setWeight(QFont.DemiBold)
        self._font_title.setLetterSpacing(QFont.AbsoluteSpacing, -0.35)
        self._font_artist = QFont(FONT_FAMILY)
        self._font_artist.setPixelSize(13)
        self._font_artist.setWeight(QFont.Medium)
        self._font_artist.setLetterSpacing(QFont.AbsoluteSpacing, -0.1)
        self._font_album = QFont(FONT_FAMILY)
        self._font_album.setPixelSize(12)
        self._font_album.setWeight(QFont.Normal)
        self._font_time = QFont(FONT_FAMILY)
        self._font_time.setPixelSize(13)
        self._font_time.setWeight(QFont.Normal)
        # Fonts used by the extended lyrics / expanded detail area
        self._font_section = QFont(FONT_FAMILY)
        self._font_section.setPixelSize(10)
        self._font_section.setWeight(QFont.DemiBold)
        self._font_section.setLetterSpacing(QFont.AbsoluteSpacing, 1.15)
        self._font_label = QFont(FONT_FAMILY)
        self._font_label.setPixelSize(9)
        self._font_label.setWeight(QFont.DemiBold)
        self._font_label.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        self._font_value = QFont(FONT_FAMILY)
        self._font_value.setPixelSize(12)
        self._font_value.setWeight(QFont.Normal)
        self._font_hint = QFont(FONT_FAMILY)
        self._font_hint.setPixelSize(9)
        self._font_hint.setWeight(QFont.Normal)
        self._font_badge = QFont(FONT_FAMILY)
        self._font_badge.setPixelSize(9)
        self._font_badge.setWeight(QFont.DemiBold)
        self._font_badge.setLetterSpacing(QFont.AbsoluteSpacing, 0.65)
        self._font_lyrics_active = QFont(FONT_FAMILY)
        self._font_lyrics_active.setPixelSize(14)
        self._font_lyrics_active.setWeight(QFont.DemiBold)
        self._font_lyrics = QFont(FONT_FAMILY)
        self._font_lyrics.setPixelSize(12)
        self._font_lyrics.setWeight(QFont.Normal)
        self._font_lyrics_small = QFont(FONT_FAMILY)
        self._font_lyrics_small.setPixelSize(11)
        self._font_lyrics_small.setWeight(QFont.Normal)

        # Dynamic smoked-glass background (rendered and cross-faded on theme change)
        self._bg = render_background(
            WINDOW_W, WINDOW_H, PANEL_X, PANEL_Y,
            palette=self._display_palette, blur_pixmap=None, panel_h=PANEL_H,
        )

        # ---- Child widgets (geometry measured from the reference) ----
        self.pill = SourcePill(self)
        self.pill.move(PANEL_X + 250, PANEL_Y + 9)

        self.art = AlbumArt(self)
        self.art.move(PANEL_X + 22, PANEL_Y + 54)

        self.logo_btn = IconButton("spotify", 40, 28.5, "OPEN SPOTIFY", self)
        self.logo_btn.move(PANEL_X + 712, PANEL_Y + 18)

        self.heart = IconButton("heart", 40, 31, "Like", self)
        self.heart.move(PANEL_X + 662, PANEL_Y + 63)

        self.device_btn = IconButton(
            "device", 40, 29, "Spotify Connect devices", self,
            bg_color=col(20, 18, 21, 255),
        )
        self.device_btn.move(PANEL_X + 715, PANEL_Y + 63)

        self.more_btn = IconButton("more", 30, 21, "Track actions", self)
        self.more_btn.move(PANEL_X + 621, PANEL_Y + 89)

        self.seek = SeekBar(self)
        self.seek.move(PANEL_X + 22, PANEL_Y + 209)

        self.visualizer = Visualizer(self)
        self.visualizer.move(PANEL_X + 193, PANEL_Y + 194)

        self.volume_btn = IconButton("volume", 38, 30, "Mute", self)
        self.volume_btn.move(PANEL_X + 29, PANEL_Y + 263)

        self.vol_slider = VolumeSlider(self)
        self.vol_slider.move(PANEL_X + 69, PANEL_Y + 270)

        self.shuffle_btn = IconButton("shuffle", 44, 30.5, "Shuffle: Off", self)
        self.shuffle_btn.move(PANEL_X + 259, PANEL_Y + 259)

        self.prev_btn = IconButton("prev", 40, 31, "Previous track", self)
        self.prev_btn.move(PANEL_X + 338, PANEL_Y + 261)

        self.play_btn = IconButton("playpause", 54, 24, "Play", self)
        self.play_btn.move(PANEL_X + 409, PANEL_Y + 253)

        self.next_btn = IconButton("next", 40, 31, "Next track", self)
        self.next_btn.move(PANEL_X + 496, PANEL_Y + 261)

        self.repeat_btn = IconButton("repeat", 40, 31, "Repeat: Off", self)
        self.repeat_btn.move(PANEL_X + 573, PANEL_Y + 260)

        self.lyrics_btn = IconButton("lyrics", 38, 22.5, "Show lyrics", self)
        self.lyrics_btn.move(PANEL_X + 648, PANEL_Y + 260)
        self.expand_btn = IconButton("expand", 38, 22.5,
                                     "Expand details & settings", self)
        self.expand_btn.move(PANEL_X + 694, PANEL_Y + 260)

        # Expanded-view glass chips (hidden while compact)
        self._expanded_widgets = []
        self.qa_like = GlassAction("Like", "heart", 151, 28, False, self)
        self.qa_existing = GlassAction("Add to playlist", "note", 151, 28,
                                       False, self)
        self.qa_new = GlassAction("New playlist", "plus", 151, 28, False, self)
        self.qa_open = GlassAction("Open Spotify", "spotify", 151, 28, False, self)
        self.set_visualizer = GlassAction("Visualizer", "bars", 151, 28, True, self)
        self.set_lyrics = GlassAction("Lyrics", "lyrics", 151, 28, True, self)
        for widget, (lx, ly) in (
            (self.qa_like, (34, 452)),
            (self.qa_existing, (191, 452)),
            (self.qa_new, (34, 484)),
            (self.qa_open, (191, 484)),
            (self.set_visualizer, (34, 530)),
            (self.set_lyrics, (191, 530)),
        ):
            widget.move(PANEL_X + lx, PANEL_Y + ly)
            widget.hide()
            self._expanded_widgets.append(widget)

        # Dropdowns are created last so they stack above every other child
        self.menu = SourceMenu(self)
        self.menu.move(PANEL_X + 316 - int(SourceMenu.MARGIN),
                       PANEL_Y + 47 - int(SourceMenu.CARD_TOP))
        self.quick_menu = QuickMenu(self)
        self.device_menu = DeviceMenu(self)

        # ---- Signals ----
        self.pill.clicked.connect(self._toggle_menu)
        self.logo_btn.clicked.connect(self.open_native)
        self.device_btn.clicked.connect(self._toggle_device_menu)
        self.more_btn.clicked.connect(self._on_more_clicked)
        self.heart.clicked.connect(self._on_heart)
        self.lyrics_btn.clicked.connect(self._toggle_lyrics)
        self.expand_btn.clicked.connect(self._toggle_expanded)
        self.volume_btn.clicked.connect(self._on_volume_icon)
        self.prev_btn.clicked.connect(self._on_prev)
        self.play_btn.clicked.connect(self._on_playpause)
        self.next_btn.clicked.connect(self._on_next)
        self.shuffle_btn.clicked.connect(self._on_shuffle)
        self.repeat_btn.clicked.connect(self._on_repeat)

        self.seek.seekPreview.connect(self._on_seek_preview)
        self.seek.seekRequested.connect(self._on_seek_requested)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        self.vol_slider.released.connect(self._on_volume_released)

        self.menu.playlistChosen.connect(self._on_playlist_chosen)
        self.menu.connectRequested.connect(self._on_menu_connect)
        self.menu.retryRequested.connect(self._on_menu_retry)
        self.menu.browseRequested.connect(self._on_menu_browse)

        self.qa_like.clicked.connect(lambda: self._toggle_like(self.qa_like))
        self.qa_existing.clicked.connect(self._on_quick_existing_from_expanded)
        self.qa_new.clicked.connect(self._on_new_playlist)
        self.qa_open.clicked.connect(self.open_native)
        self.set_visualizer.clicked.connect(self._toggle_visualizer)
        self.set_lyrics.clicked.connect(self._toggle_lyrics)
        self.quick_menu.activated.connect(self._on_quick_activated)
        self.quick_menu.backRequested.connect(self._show_quick_main)
        self.device_menu.deviceChosen.connect(self._on_device_chosen)
        self.device_menu.openSpotifyRequested.connect(self._on_device_open_spotify)
        self.device_menu.refreshRequested.connect(self._load_devices)
        self.device_menu.connectRequested.connect(self._on_device_connect)

        self.network = QNetworkAccessManager(self)


        self._vol_timer = QTimer(self)
        self._vol_timer.setSingleShot(True)
        self._vol_timer.timeout.connect(self._flush_volume)

        self.progress_timer = QTimer(self)
        self.progress_timer.timeout.connect(self._on_progress_tick)
        self.progress_timer.start(100)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.start(1000)

        self.start_attempts = 0
        self.start_timer = QTimer(self)
        self.start_timer.timeout.connect(self.check_startup)

        # Watches for the native Spotify window raising itself (for example
        # after MPRIS OpenUri) and keeps it minimized in the background.
        self._native_guard_timer = QTimer(self)
        self._native_guard_timer.timeout.connect(self._guard_native_window)
        self._native_guard_timer.start(350)

        # Tight burst polling right after OpenUri / background startup so the
        # transient window that Spotify maps is hidden again almost immediately.
        self._suppress_until = 0.0
        self._suppress_fast_until = 0.0
        self._native_suppress_timer = QTimer(self)
        self._native_suppress_timer.setInterval(30)
        self._native_suppress_timer.timeout.connect(self._suppress_tick)

        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(33)
        self._theme_timer.timeout.connect(self._on_theme_tick)

        self._viz_timer = QTimer(self)
        self._viz_timer.setInterval(70)
        self._viz_timer.timeout.connect(self._on_viz_tick)

        self._apply_accent_live(self.accent)
        self._update_feature_widgets()
        self._update_heart_tooltip()
        self._sync_action_widgets()
        self._web_bootstrap_pending = False
        if start_hidden:
            # Background helper: stay completely idle until the first show.
            self._set_live_timers(False)
            self._web_bootstrap_pending = self.auth.is_connected()
        else:
            self._sync_cava_feed()
            self.refresh()
            if self.auth.is_connected():
                QTimer.singleShot(150, self._bootstrap_web)

    # ------------------------------------------------------------------ paint
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        if self._bg_old is not None:
            p.drawPixmap(0, 0, self._bg_old)
            p.save()
            p.setOpacity(max(0.0, min(1.0, self._bg_blend)))
            p.drawPixmap(0, 0, self._bg)
            p.restore()
        elif self._bg is not None:
            p.drawPixmap(0, 0, self._bg)

        left = PANEL_X + 193.0
        text_w = 414.0

        # Track title (leaves room for the three-dot track-actions control)
        fm = QFontMetrics(self._font_title)
        title = fm.elidedText(self.track_title, Qt.ElideRight, int(text_w))
        p.setFont(self._font_title)
        p.setPen(col(250, 249, 248, 253))
        p.drawText(QRectF(left, PANEL_Y + 86.0, text_w, 36.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), title)

        # Artist
        fm = QFontMetrics(self._font_artist)
        artist = fm.elidedText(self.artist_text, Qt.ElideRight, int(text_w))
        p.setFont(self._font_artist)
        p.setPen(col(202, 203, 211, 243))
        p.drawText(QRectF(left, PANEL_Y + 117.0, text_w, 26.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), artist)

        # Album (subtle, still readable over artwork blur)
        if self.album_text:
            fm = QFontMetrics(self._font_album)
            album = fm.elidedText(self.album_text, Qt.ElideRight, int(text_w))
            p.setFont(self._font_album)
            p.setPen(col(142, 145, 156, 228))
            p.drawText(QRectF(left, PANEL_Y + 140.0, text_w, 20.0),
                       int(Qt.AlignLeft | Qt.AlignVCenter), album)

        # Time labels under the seek bar
        p.setFont(self._font_time)
        fm = QFontMetrics(self._font_time)
        cur_text = (self._seek_preview_text
                    if self._seek_preview_text is not None
                    else self._current_text)
        dur_text = self._duration_text if self.length_us > 0 else "0:00"
        lx = PANEL_X + 33.0
        ly = PANEL_Y + 229.0
        lw = fm.horizontalAdvance(cur_text) + 4
        p.setPen(col(244, 244, 247, 246))
        p.drawText(QRectF(lx, ly, lw, 20.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), cur_text)
        rx = PANEL_X + 740.0
        rw = fm.horizontalAdvance(dur_text) + 4
        p.setPen(col(208, 209, 217, 238))
        p.drawText(QRectF(rx - rw, ly, rw, 20.0),
                   int(Qt.AlignRight | Qt.AlignVCenter), dur_text)

        if self._panel_h > PANEL_H:
            self._paint_extended(p)
        p.end()

    def _paint_extended(self, p):
        ac = self.accent
        # Hairline boundary between the compact HUD and the lower drawer
        sy = PANEL_Y + PANEL_H + 2.0
        g = QLinearGradient(PANEL_X + 28.0, 0, PANEL_X + PANEL_W - 28.0, 0)
        g.setColorAt(0.0, with_alpha(ac, 0))
        g.setColorAt(0.22, col(255, 255, 255, 30))
        g.setColorAt(0.5, with_alpha(mix_color(ac, QColor(255, 255, 255), 0.3), 110))
        g.setColorAt(0.78, col(255, 255, 255, 26))
        g.setColorAt(1.0, with_alpha(ac, 0))
        p.setPen(QPen(QBrush(g), 1.0))
        p.drawLine(QPointF(PANEL_X + 26.0, sy), QPointF(PANEL_X + PANEL_W - 26.0, sy))
        if self.expanded:
            self._paint_expanded(p)
        else:
            self._paint_lyrics_card(p, expanded=False)

    def _paint_expanded(self, p):
        ac = self.accent
        # Vertical divider between details/actions and lyrics
        dx = PANEL_X + 360.0
        g = QLinearGradient(0, PANEL_Y + 338.0, 0, PANEL_Y + 576.0)
        g.setColorAt(0.0, col(255, 255, 255, 0))
        g.setColorAt(0.25, col(255, 255, 255, 28))
        g.setColorAt(0.75, col(255, 255, 255, 24))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setPen(QPen(QBrush(g), 1.0))
        p.drawLine(QPointF(dx, PANEL_Y + 338.0), QPointF(dx, PANEL_Y + 576.0))

        # ---- Left column: section headers + track/album details ----
        hx = PANEL_X + 34.0
        p.setFont(self._font_section)
        p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.42), 224))
        p.drawText(QRectF(hx, PANEL_Y + 336.0, 308.0, 16.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), "TRACK & ALBUM DETAILS")
        runtime = "—"
        if self.length_us > 0:
            runtime = "%s · %s" % (self._duration_text,
                                   "Playing" if self.playing else "Paused")
        elif self.playing:
            runtime = "Playing"
        elif self.track_title:
            runtime = "Paused"
        details = [
            ("ALBUM", self.album_text or "—"),
            ("ARTIST", self.artist_text or "—"),
            ("SOURCE", self.source_label or "—"),
            ("RUNTIME", runtime),
        ]
        for i, (label, value) in enumerate(details):
            ry = PANEL_Y + 355.0 + i * 20.5
            p.setFont(self._font_label)
            p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.25), 198))
            p.drawText(QRectF(hx, ry, 66.0, 18.0),
                       int(Qt.AlignLeft | Qt.AlignVCenter), label)
            p.setFont(self._font_value)
            p.setPen(col(234, 236, 244, 242))
            fmv = QFontMetrics(self._font_value)
            p.drawText(QRectF(hx + 70.0, ry, 238.0, 18.0),
                       int(Qt.AlignLeft | Qt.AlignVCenter),
                       fmv.elidedText(str(value), Qt.ElideRight, 236))

        p.setFont(self._font_section)
        p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.42), 224))
        p.drawText(QRectF(hx, PANEL_Y + 437.0, 308.0, 15.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), "QUICK ACTIONS")
        p.drawText(QRectF(hx, PANEL_Y + 515.0, 130.0, 15.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), "SETTINGS")
        if not self.visualizer_enabled:
            vis_status = "VISUALIZER · OFF"
        elif self._cava_ok:
            vis_status = "VISUALIZER · CAVA AUDIO"
        else:
            vis_status = "VISUALIZER · ACTIVITY FALLBACK"
        p.setFont(self._font_label)
        p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.2), 178))
        p.drawText(QRectF(hx + 130.0, PANEL_Y + 515.0, 178.0, 15.0),
                   int(Qt.AlignRight | Qt.AlignVCenter), vis_status)
        p.setFont(self._font_hint)
        p.setPen(col(168, 171, 184, 206))
        p.drawText(QRectF(hx, PANEL_Y + 565.0, 308.0, 14.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter),
                   "Space play/pause · Shift+N next · Shift+P prev · Shift+S shuffle")

        # ---- Right column: Lyrics card ----
        self._paint_lyrics_card(p, expanded=True)

    def _lyrics_card_geometry(self, expanded):
        if expanded:
            card = QRectF(PANEL_X + 368.0, PANEL_Y + 338.0, 384.0, 238.0)
            body = QRectF(card.left() + 14.0, card.top() + 32.0,
                          card.width() - 28.0, card.height() - 46.0)
        else:
            card = QRectF(PANEL_X + 34.0, PANEL_Y + 334.0, 712.0, 108.0)
            body = QRectF(card.left() + 14.0, card.top() + 24.0,
                          card.width() - 28.0, card.height() - 34.0)
        return card, body

    def _lyrics_badge(self):
        if not self.lyrics_enabled:
            return "OFF"
        state = self._lyrics_state
        if state == "synced":
            return "SYNCED · LRCLIB"
        if state == "plain":
            return "UNSYNCED · LRCLIB"
        if state == "instrumental":
            return "INSTRUMENTAL"
        if state == "loading":
            return "SEARCHING"
        if state == "error":
            return "SERVICE ERROR"
        if state == "not_found":
            return "NO MATCH"
        if state == "unavailable":
            return "UNAVAILABLE"
        return ""

    def _paint_lyrics_card(self, p, expanded):
        ac = self.accent
        card, body = self._lyrics_card_geometry(expanded)
        self._lyrics_body_rect = body
        path = QPainterPath()
        path.addRoundedRect(card, 11.5, 11.5)
        g = QLinearGradient(0, card.top(), 0, card.bottom())
        g.setColorAt(0.0, col(17, 18, 22, 148))
        g.setColorAt(1.0, col(8, 9, 12, 116))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        rg = QRadialGradient(QPointF(card.right() - 18, card.top() + 8), 120)
        rg.setColorAt(0.0, with_alpha(ac, 34))
        rg.setColorAt(1.0, with_alpha(ac, 0))
        p.setBrush(QBrush(rg))
        p.drawRect(card)
        g = QLinearGradient(0, card.top(), 0, card.top() + 28)
        g.setColorAt(0.0, col(255, 255, 255, 18))
        g.setColorAt(1.0, col(255, 255, 255, 0))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(card.left(), card.top(), card.width(), 28))
        p.restore()
        g = QLinearGradient(card.left(), card.top(), card.right(), card.bottom())
        g.setColorAt(0.0, col(255, 255, 255, 64))
        g.setColorAt(0.45, col(255, 255, 255, 20))
        g.setColorAt(1.0, with_alpha(ac, 82))
        p.setPen(QPen(QBrush(g), 1.1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        header_top = card.top() + (7.0 if expanded else 5.0)
        hx = card.left() + 14.0
        p.setFont(self._font_section)
        p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.42), 230))
        p.drawText(QRectF(hx, header_top, 130.0, 16.0),
                   int(Qt.AlignLeft | Qt.AlignVCenter), "LYRICS")
        badge = self._lyrics_badge()
        if badge and (self.lyrics_enabled or expanded):
            p.setFont(self._font_badge)
            fmb = QFontMetrics(self._font_badge)
            bw = fmb.horizontalAdvance(badge) + 16.0
            br = QRectF(card.right() - 12.0 - bw, header_top - 0.5, bw, 17.0)
            bpath = QPainterPath()
            bpath.addRoundedRect(br, 8.5, 8.5)
            strong = self._lyrics_state in ("synced", "plain")
            p.setPen(QPen(with_alpha(ac, 112 if strong else 56), 1.0))
            p.setBrush(with_alpha(ac, 34 if strong else 16))
            p.drawPath(bpath)
            p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.56), 244)
                     if strong else col(196, 199, 212, 224))
            p.drawText(br, int(Qt.AlignCenter), badge)
        self._paint_lyrics_body(p, body, expanded)

    def _draw_centered_message(self, p, body, main, sub):
        ac = self.accent
        p.setFont(self._font_lyrics_active)
        if body.height() >= 130:
            main_font = self._font_lyrics_active
            main_font.setPixelSize(14)
        else:
            main_font = self._font_lyrics_active
            main_font.setPixelSize(12)
        p.setFont(main_font)
        p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.74), 242))
        mr = QRectF(body.left() + 10, body.center().y() - 23.0,
                    body.width() - 20, 24.0)
        p.drawText(mr, int(Qt.AlignHCenter | Qt.AlignVCenter), main)
        if sub:
            p.setFont(self._font_lyrics_small)
            p.setPen(col(170, 173, 187, 220))
            sr = QRectF(body.left() + 16, body.center().y() + 2.0,
                        body.width() - 32, min(40.0, body.height() / 2.0))
            p.drawText(sr, int(Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap), sub)

    def _wrap_plain_lines(self, lines, font, width):
        fm = QFontMetrics(font)
        out = []
        for line in lines:
            words = str(line).split()
            if not words:
                continue
            cur = ""
            for word in words:
                cand = word if not cur else cur + " " + word
                if not cur or fm.horizontalAdvance(cand) <= width:
                    cur = cand
                else:
                    out.append(cur)
                    cur = word
            if cur:
                out.append(cur)
        return out

    def _paint_lyrics_body(self, p, body, expanded):
        ac = self.accent
        if not self.lyrics_enabled:
            self._draw_centered_message(
                p, body, "Lyrics are off",
                "Use the Lyrics button to load lyrics from LRCLIB."
            )
            return
        state = self._lyrics_state
        if state in ("idle", "loading"):
            self._draw_centered_message(
                p, body, "Searching LRCLIB…", "Looking for synced lyrics"
            )
            return
        if state == "unavailable":
            self._draw_centered_message(
                p, body, "Lyrics unavailable",
                self._lyrics_message or "Lyrics are unavailable for this item."
            )
            return
        if state == "not_found":
            self._draw_centered_message(
                p, body, "No lyrics found",
                self._lyrics_message or "LRCLIB has no match for this track."
            )
            return
        if state == "error":
            msg = self._lyrics_message or "Could not reach the lyrics service."
            self._draw_centered_message(
                p, body, "Lyrics unavailable",
                msg + " · Click here to retry."
            )
            return
        if state == "instrumental":
            self._draw_centered_message(
                p, body, "Instrumental track", "No lyrics for this track."
            )
            return

        if state == "plain":
            font = self._font_lyrics if expanded else self._font_lyrics_small
            p.setFont(font)
            wrapped = self._wrap_plain_lines(self._lyrics_plain, font, body.width() - 24.0)
            fm = QFontMetrics(font)
            line_h = fm.height() + (4.0 if expanded else 2.0)
            max_lines = max(1, int(body.height() // line_h))
            self._lyrics_scroll_max = max(0, len(wrapped) - max_lines)
            self._lyrics_scroll = max(0, min(self._lyrics_scroll, self._lyrics_scroll_max))
            y = body.top() + 1.0
            visible = wrapped[self._lyrics_scroll:self._lyrics_scroll + max_lines]
            for line in visible:
                p.setPen(col(228, 230, 239, 232))
                p.drawText(QRectF(body.left() + 12.0, y, body.width() - 24.0, line_h),
                           int(Qt.AlignHCenter | Qt.AlignTop),
                           fm.elidedText(line, Qt.ElideRight, int(body.width() - 24.0)))
                y += line_h
            if self._lyrics_scroll_max > 0:
                p.setFont(self._font_label)
                p.setPen(with_alpha(ac, 170))
                p.drawText(QRectF(body.left() + 8.0, body.bottom() - 13.0,
                                  body.width() - 16.0, 12.0),
                           int(Qt.AlignRight | Qt.AlignVCenter),
                           "SCROLL %d/%d" % (self._lyrics_scroll + 1,
                                             self._lyrics_scroll_max + 1))
            return

        if state != "synced" or not self._lyrics_lines:
            self._draw_centered_message(
                p, body, "No lyrics found",
                "LRCLIB has no match for this track."
            )
            return

        pos = self._current_lyrics_pos_sec()
        active = self._active_lyric_index(pos)
        self._lyrics_active_idx = active
        lines = self._lyrics_lines
        if active < 0:
            # Before the first timestamp: show upcoming lines quietly, with no false highlight.
            count = 5 if expanded else 3
            top_lines = [(i, False, 0) for i in range(min(count, len(lines)))]
            row_h = 22.0 if expanded else 17.0
            total = len(top_lines) * row_h
            y = body.center().y() - total / 2.0
            p.setFont(self._font_lyrics if expanded else self._font_lyrics_small)
            fmo = QFontMetrics(p.font())
            for idx, _, _ in top_lines:
                p.setPen(col(166, 169, 184, 185))
                p.drawText(QRectF(body.left() + 12.0, y, body.width() - 24.0, row_h),
                           int(Qt.AlignHCenter | Qt.AlignVCenter),
                           fmo.elidedText(lines[idx][1], Qt.ElideRight, int(body.width() - 24.0)))
                y += row_h
            return

        offsets = [-2, -1, 0, 1, 2] if expanded else [-1, 0, 1]
        entries = []
        for off in offsets:
            idx = active + off
            if 0 <= idx < len(lines):
                entries.append((idx, off == 0, off, lines[idx][1]))
        active_font = QFont(self._font_lyrics_active)
        active_font.setPixelSize(14 if expanded else 12)
        other_font = QFont(self._font_lyrics if expanded else self._font_lyrics_small)
        other_font.setPixelSize(12 if expanded else 10)
        fm_active = QFontMetrics(active_font)
        active_w = body.width() - 26.0
        active_text = next((text for idx, is_act, _, text in entries if is_act), "")
        active_br = fm_active.boundingRect(
            QRect(0, 0, int(active_w), 120),
            int(Qt.TextWordWrap | Qt.AlignLeft), active_text
        )
        active_h = max(20.0, min(42.0 if expanded else 34.0,
                                 active_br.height() + (4.0 if expanded else 2.0)))
        other_h = 22.0 if expanded else 17.0
        total_h = sum(active_h if is_act else other_h for _, is_act, _, _ in entries)
        y = body.center().y() - total_h / 2.0
        for idx, is_act, off, text in entries:
            h = active_h if is_act else other_h
            if is_act:
                p.setFont(active_font)
                p.setPen(with_alpha(mix_color(ac, QColor(255, 255, 255), 0.78), 253))
                p.drawText(QRectF(body.left() + 12.0, y, active_w, h),
                           int(Qt.TextWordWrap | Qt.AlignHCenter | Qt.AlignVCenter), text)
                # tiny accent marker beside the active line
                p.setPen(Qt.NoPen)
                p.setBrush(with_alpha(ac, 218))
                p.drawRoundedRect(QRectF(body.left() + 3.5, y + (h - 12.0) / 2.0, 2.2, 12.0),
                                  1.1, 1.1)
            else:
                p.setFont(other_font)
                fm_other = QFontMetrics(other_font)
                dist = abs(off)
                alpha = 178 if dist >= 2 else 162
                if off < 0:
                    alpha = 152 if dist == 1 else 112
                p.setPen(col(198, 201, 216, alpha))
                p.drawText(QRectF(body.left() + 12.0, y, body.width() - 24.0, h),
                           int(Qt.AlignHCenter | Qt.AlignVCenter),
                           fm_other.elidedText(text, Qt.ElideRight, int(body.width() - 24.0)))
            y += h

    def _current_lyrics_pos_sec(self):
        if self.length_us <= 0:
            return 0.0
        pos = self.pos_us
        if self.playing:
            pos = self.pos_us + int((time.monotonic() - self._pos_stamp) * 1_000_000)
        pos = max(0, min(pos, self.length_us))
        return pos / 1_000_000.0

    def _active_lyric_index(self, pos_sec):
        idx = -1
        for i, (stamp, _text) in enumerate(self._lyrics_lines):
            if stamp <= pos_sec + 0.04:
                idx = i
            else:
                break
        return idx

    def _set_texts(self, title, artist, album):
        if (title, artist, album) == (self.track_title, self.artist_text,
                                      self.album_text):
            return
        self.track_title = title
        self.artist_text = artist
        self.album_text = album
        self.update()

    # ------------------------------------------------- overlay + shortcut logic
    def _install_app_filter(self):
        if self._filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._filter_installed = True

    def _remove_app_filter(self):
        if not self._filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._filter_installed = False

    def _widget_contains_global(self, widget, global_pos):
        if widget is None or not widget.isVisible():
            return False
        try:
            return widget.rect().contains(widget.mapFromGlobal(global_pos))
        except Exception:
            return False

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype == QEvent.KeyPress and isinstance(obj, QWidget):
            if QApplication.activeModalWidget() is not None:
                return super().eventFilter(obj, event)
            if self.menu.isVisible():
                if event.key() == Qt.Key_Escape:
                    if self.menu.has_query():
                        self.menu.clear_search()
                    else:
                        self._close_menu()
                    return True
                if self.menu.handle_key(event):
                    return True
                return super().eventFilter(obj, event)
            if self.quick_menu.isVisible():
                if event.key() == Qt.Key_Escape:
                    self._close_quick_menu()
                    return True
                if self.quick_menu.handle_key(event):
                    return True
                return super().eventFilter(obj, event)
            if self.device_menu.isVisible():
                if event.key() == Qt.Key_Escape:
                    self._close_device_menu()
                    return True
                return super().eventFilter(obj, event)
            if self._handle_hud_shortcut(event):
                return True
            return super().eventFilter(obj, event)
        if etype == QEvent.MouseButtonPress:
            try:
                gp = event.globalPos()
            except Exception:
                gp = None
            if gp is not None:
                if self.menu.isVisible():
                    in_menu = self._widget_contains_global(self.menu, gp)
                    in_pill = self._widget_contains_global(self.pill, gp)
                    if not in_menu and not in_pill:
                        self._close_menu()
                if self.quick_menu.isVisible():
                    in_menu = self._widget_contains_global(self.quick_menu, gp)
                    in_btn = self._widget_contains_global(self.more_btn, gp)
                    if not in_menu and not in_btn:
                        self._close_quick_menu()
                if self.device_menu.isVisible():
                    in_menu = self._widget_contains_global(self.device_menu, gp)
                    in_btn = self._widget_contains_global(self.device_btn, gp)
                    if not in_menu and not in_btn:
                        self._close_device_menu()
        return super().eventFilter(obj, event)

    def _handle_hud_shortcut(self, event):
        if not self.isVisible():
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        try:
            if QApplication.activeWindow() is not self:
                return False
        except Exception:
            return False
        fw = QApplication.focusWidget()
        if fw is not None:
            cls = ""
            try:
                cls = fw.metaObject().className()
            except Exception:
                cls = ""
            if any(tok in cls for tok in ("LineEdit", "TextEdit", "PlainTextEdit",
                                          "ComboBox", "SpinBox")):
                return False
        key = event.key()
        mods = event.modifiers()
        action = None
        if key == Qt.Key_Space and mods == Qt.NoModifier:
            action = "playpause"
        elif mods == Qt.ShiftModifier:
            if key == Qt.Key_N:
                action = "next"
            elif key == Qt.Key_P:
                action = "prev"
            elif key == Qt.Key_S:
                action = "shuffle"
        if action is None:
            return False
        if event.isAutoRepeat():
            return True
        if action == "playpause":
            self._on_playpause()
        elif action == "next":
            self._on_next()
        elif action == "prev":
            self._on_prev()
        elif action == "shuffle":
            self._on_shuffle()
        return True

    def _close_quick_menu(self):
        if getattr(self, "quick_menu", None) is not None and self.quick_menu.isVisible():
            self.quick_menu.hide()
        if getattr(self, "more_btn", None) is not None:
            self.more_btn.active = False
            self.more_btn.update()

    def _close_device_menu(self):
        if getattr(self, "device_menu", None) is not None and self.device_menu.isVisible():
            self.device_menu.hide()
        if getattr(self, "device_btn", None) is not None:
            self.device_btn.active = False
            self.device_btn.update()

    def _close_all_overlays(self):
        self._close_menu()
        self._close_quick_menu()
        self._close_device_menu()

    def _point_in_track_info(self, pos):
        return (PANEL_X + 188.0 <= pos.x() <= PANEL_X + 614.0
                and PANEL_Y + 80.0 <= pos.y() <= PANEL_Y + 166.0)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton and self._point_in_track_info(event.pos()):
            self._open_quick_menu_at(event.pos())
            event.accept()
            return
        if (event.button() == Qt.LeftButton and self.lyrics_enabled
                and self._lyrics_state == "error"
                and not self._lyrics_body_rect.isEmpty()
                and self._lyrics_body_rect.contains(event.pos())):
            self._ensure_lyrics_loaded(force=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        if (self.lyrics_enabled and self._lyrics_state == "plain"
                and not self._lyrics_body_rect.isEmpty()
                and self._lyrics_body_rect.contains(event.pos())):
            delta = event.angleDelta().y()
            step = -1 if delta > 0 else (1 if delta < 0 else 0)
            if step:
                new_scroll = max(0, min(self._lyrics_scroll_max,
                                        self._lyrics_scroll + step))
                if new_scroll != self._lyrics_scroll:
                    self._lyrics_scroll = new_scroll
                    self.update()
            event.accept()
            return
        super().wheelEvent(event)

    def _menu_anchor(self):
        return (PANEL_X + 316 - int(SourceMenu.MARGIN),
                PANEL_Y + 47 - int(SourceMenu.CARD_TOP))

    def _load_playlist_state(self):
        try:
            raw = json.loads(Path(STATE_FILE).read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        recent = raw.get("recent_playlists") if isinstance(raw, dict) else None
        if isinstance(recent, list):
            seen = set()
            out = []
            for key in recent:
                if isinstance(key, str) and key and key not in seen:
                    seen.add(key)
                    out.append(key)
            self._recent_playlists = out[:300]
        else:
            self._recent_playlists = []
        last = raw.get("last_context_key") if isinstance(raw, dict) else None
        self._last_context_key = last if isinstance(last, str) and last else None
        vis = raw.get("visualizer_enabled") if isinstance(raw, dict) else None
        if isinstance(vis, bool):
            self.visualizer_enabled = vis

    def _save_playlist_state(self):
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(str(CONFIG_DIR), 0o700)
            except OSError:
                pass
            data = {
                "recent_playlists": list(self._recent_playlists),
                "last_context_key": self._last_context_key or "",
                "visualizer_enabled": bool(getattr(self, "visualizer_enabled", True)),
            }
            tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, indent=2)
                os.chmod(str(tmp), 0o600)
                os.replace(str(tmp), str(STATE_FILE))
            except Exception:
                try:
                    os.unlink(str(tmp))
                except OSError:
                    pass
                raise
        except Exception:
            pass

    def _bump_recent(self, key):
        recent = [k for k in self._recent_playlists if k != key]
        recent.insert(0, key)
        self._recent_playlists = recent[:300]
        self._last_context_key = key
        self._save_playlist_state()
        self._refresh_menu_if_open()

    def _mark_played(self, key):
        if not key:
            return
        self._bump_recent(key)

    def _note_context_played(self, key):
        if not key or key == self._last_context_key:
            return
        self._bump_recent(key)

    def _ordered_menu_rows(self):
        """Liked Songs + playlists ordered by locally learned recency."""
        entries = []
        if self.liked_uri:
            entries.append(("__liked__", {
                "kind": "liked", "label": "Liked Songs",
                "icon": "heart", "uri": self.liked_uri,
            }))
        if self.playlists:
            for item in self.playlists:
                entries.append((item["id"], {
                    "kind": "playlist", "label": item["name"],
                    "icon": "note", "uri": item["uri"],
                }))
        recent_index = {key: i for i, key in enumerate(self._recent_playlists)}
        played = sorted(
            (entry for entry in entries if entry[0] in recent_index),
            key=lambda entry: recent_index[entry[0]],
        )
        unplayed = [entry for entry in entries
                    if entry[0] not in recent_index]
        return [row for _, row in played + unplayed]

    def _menu_content(self):
        if not self.auth.is_connected():
            messages = [
                "Connect Spotify to browse your playlists and Liked Songs."
            ]
            rows = [{
                "kind": "connect", "label": "Connect Spotify…",
                "icon": "spotify", "primary": True,
            }]
            return messages, rows, "Get Client ID…"
        messages = []
        rows = self._ordered_menu_rows()
        if self.playlists is None:
            if self.playlists_state == "error":
                messages.append(
                    "Couldn't load your playlists: %s"
                    % (self.playlists_error or "unknown error")
                )
                rows.append({"kind": "retry", "label": "Retry", "icon": "retry"})
            else:
                messages.append("Loading your playlists…")
        else:
            if self.playlists_error:
                messages.append(self.playlists_error)
            elif not self.playlists and not self.liked_uri:
                messages.append("No playlists found in this Spotify account.")
            elif not self.playlists and self.liked_uri:
                messages.append("No playlists yet — showing Liked Songs only.")
        return messages, rows, "Browse Playlists…"

    def _refresh_menu_if_open(self):
        if not self.menu.isVisible():
            return
        messages, rows, footer_text = self._menu_content()
        self.menu.set_content(
            messages, rows, show_footer=True,
            active_uri=(self.source_uri if self.source_kind == "playlist" else None),
            active_liked=(self.source_kind == "liked"),
            footer_text=footer_text,
            search_enabled=self.auth.is_connected(),
        )
        self.menu.move(*self._menu_anchor())
        self.menu.raise_()

    def _toggle_menu(self):
        if self.menu.isVisible():
            self._close_menu()
            return
        self._close_quick_menu()
        self._close_device_menu()
        if self.auth.is_connected():
            now = time.time()
            if self.playlists is None and self.playlists_state != "loading":
                self.load_playlists()
            elif (self.playlists_loaded_at
                  and now - self.playlists_loaded_at > 60.0
                  and self.playlists_state != "loading"):
                self.load_playlists(force=True)
        messages, rows, footer_text = self._menu_content()
        self.menu.reset_search()
        self.menu.set_content(
            messages, rows, show_footer=True,
            active_uri=(self.source_uri if self.source_kind == "playlist" else None),
            active_liked=(self.source_kind == "liked"),
            footer_text=footer_text,
            search_enabled=self.auth.is_connected(),
        )
        self.menu.move(*self._menu_anchor())
        self.menu.show()
        self.menu.raise_()
        self.pill.set_open(True)
        self.activateWindow()
        self._install_app_filter()

    def _close_menu(self):
        if getattr(self, "menu", None) is not None and self.menu.isVisible():
            self.menu.hide()
        if getattr(self, "pill", None) is not None:
            self.pill.set_open(False)

    # --------------------------------------------------------- menu callbacks
    def _on_playlist_chosen(self, uri, label, is_liked):
        self._close_menu()
        self._play_uri(uri, label, is_liked)

    def _on_menu_connect(self):
        self._close_menu()
        self.open_auth_dialog()

    def _on_menu_retry(self):
        self.load_playlists(force=True)

    def _on_menu_browse(self):
        self._close_menu()
        if self.auth.is_connected():
            QDesktopServices.openUrl(QUrl("https://open.spotify.com"))
        else:
            QDesktopServices.openUrl(QUrl(DASHBOARD_URL))

    # -------------------------------------------------------- Spotify account
    def _bootstrap_web(self):
        if not self.auth.is_connected():
            return
        self.load_playlists()
        self._refresh_playback_context(force=True)

    def open_auth_dialog(self, reason=""):
        self._close_all_overlays()
        before = (self.auth.is_connected(), self.auth.refresh_token,
                  self.auth.user.get("id") if self.auth.user else None,
                  self.auth.scope)
        dlg = AuthDialog(self, reason=reason)
        dlg.exec_()
        after = (self.auth.is_connected(), self.auth.refresh_token,
                 self.auth.user.get("id") if self.auth.user else None,
                 self.auth.scope)
        pending = self._pending_reauth
        if after != before:
            self.on_auth_changed()
            if self.auth.is_connected() and pending is not None:
                required, callback = pending
                self._pending_reauth = None
                if not self.auth.missing_scopes(required):
                    if callable(callback):
                        QTimer.singleShot(140, callback)
            else:
                self._pending_reauth = None
        else:
            self._pending_reauth = None
            self._refresh_menu_if_open()
        if self.isVisible():
            self.activateWindow()

    def _ensure_scopes(self, required, reason, callback=None):
        required = tuple(required or ())
        if not self.auth.is_connected():
            self._pending_reauth = (required, callback)
            self.open_auth_dialog(
                reason or "Connect Spotify to use this feature.")
            return False
        if self.auth.missing_scopes(required):
            self._pending_reauth = (required, callback)
            self.open_auth_dialog(reason)
            return False
        if callable(callback):
            callback()
        return True

    def disconnect_account(self):
        self._pending_reauth = None
        self.auth.disconnect()
        self.on_auth_changed()

    def on_auth_changed(self):
        self._ctx_gen += 1
        self._ctx_inflight = False
        self._ctx_last_attempt = 0.0
        self._optimistic_source_until = 0.0
        self._playlists_gen += 1
        self.playlists = None
        self.liked_uri = None
        self.playlists_state = "idle"
        self.playlists_error = ""
        self.playlists_loaded_at = 0.0
        self._name_fetching = set()
        self._devices_gen += 1
        self.devices = None
        self.devices_state = "idle"
        self.devices_error = ""
        self._device_transfer_pending = None
        self._close_device_menu()
        self._set_source("Playing from Spotify", None, None, None)
        self._reset_like_for_track(self.track_id)
        if self.auth.is_connected():
            self.load_playlists()
            self._refresh_playback_context(force=True)
            if self.track_id:
                self._refresh_like_for_track(self.track_id)
        self._refresh_menu_if_open()
        self._refresh_quick_menu_if_open()
        self._sync_action_widgets()
        self.update()

    def load_playlists(self, force=False):
        if not self.auth.is_connected():
            self.playlists_state = "idle"
            self.playlists = None
            self.liked_uri = None
            self._refresh_menu_if_open()
            self._refresh_quick_picker_if_open()
            return
        if self.playlists_state == "loading":
            return
        if self.playlists is not None and not force:
            return
        self.playlists_state = "loading"
        self.playlists_error = ""
        self._refresh_menu_if_open()
        self._refresh_quick_picker_if_open()
        self._playlists_gen += 1
        gen = self._playlists_gen

        def on_ok(result):
            if gen != self._playlists_gen:
                return
            playlists, liked_uri = result
            self.playlists = playlists
            self.liked_uri = liked_uri
            self.playlists_state = "ready"
            self.playlists_error = ""
            self.playlists_loaded_at = time.time()
            self._apply_source_from_lists()
            self._refresh_menu_if_open()
            self._refresh_quick_picker_if_open()

        def on_err(message):
            if gen != self._playlists_gen:
                return
            self.playlists_error = message
            if self.playlists is None:
                self.playlists_state = "error"
            else:
                self.playlists_state = "ready"
            self._refresh_menu_if_open()
            self._refresh_quick_picker_if_open()

        spawn_worker(self, self.client.fetch_playlists, on_ok, on_err)

    def _playlist_name_for_id(self, playlist_id):
        if not playlist_id:
            return None
        if playlist_id == self.auth.liked_playlist_id:
            return "Liked Songs"
        if self.playlists:
            for item in self.playlists:
                if item["id"] == playlist_id or item["uri"].endswith(playlist_id):
                    return item["name"]
        cached = self.client.cached_playlist_name(playlist_id)
        if cached and cached[0]:
            name, owner = cached
            me = (self.auth.user or {}).get("id")
            if me and owner == me and name.strip().lower() == "liked songs":
                return "Liked Songs"
            return name
        return None

    def _apply_source_from_lists(self):
        if (self.source_kind == "playlist" and self.source_playlist_id
                and not self.source_name and self.source_label == "Playing from Playlist"):
            name = self._playlist_name_for_id(self.source_playlist_id)
            if name:
                self._set_source("Playing from " + name, "playlist",
                                 self.source_uri, name,
                                 playlist_id=self.source_playlist_id)
        self._refresh_menu_if_open()

    def _fetch_playlist_name(self, playlist_id):
        if not playlist_id or playlist_id in self._name_fetching:
            return
        if not self.auth.is_connected():
            return
        self._name_fetching.add(playlist_id)
        gen = self._ctx_gen

        def on_ok(result):
            name, owner = result
            if playlist_id not in self._name_fetching:
                return
            self._name_fetching.discard(playlist_id)
            if gen != self._ctx_gen or not name:
                return
            me = (self.auth.user or {}).get("id")
            if me and owner == me and name.strip().lower() == "liked songs":
                if self.source_playlist_id == playlist_id:
                    self._set_source("Playing from Liked Songs", "liked",
                                     self.liked_uri or self.source_uri, None)
                return
            if (self.source_kind == "playlist"
                    and self.source_playlist_id == playlist_id
                    and not self.source_name):
                self._set_source("Playing from " + name, "playlist",
                                 self.source_uri, name, playlist_id=playlist_id)

        def on_err(message):
            self._name_fetching.discard(playlist_id)

        spawn_worker(self, lambda: self.client.fetch_playlist_name(playlist_id),
                     on_ok, on_err)

    # ----------------------------------------------------- playback source
    def _set_source(self, label, kind, uri, name, playlist_id=None):
        label = label or "Playing from Spotify"
        self.source_label = label
        self.source_kind = kind
        self.source_uri = uri
        self.source_name = name or ""
        self.source_playlist_id = playlist_id
        self.pill.set_text(label)
        self.pill.setToolTip(label + "\nClick to browse playlists")
        self._refresh_menu_if_open()

    def _refresh_playback_context(self, force=False):
        if not self.auth.is_connected():
            if self.source_label != "Playing from Spotify":
                self._set_source("Playing from Spotify", None, None, None)
            return
        now = time.monotonic()
        if self._ctx_inflight:
            return
        if not force and now - self._ctx_last_attempt < 8.0:
            return
        self._ctx_inflight = True
        self._ctx_last_attempt = now
        gen = self._ctx_gen

        def on_ok(ctx):
            if gen != self._ctx_gen:
                return
            self._ctx_inflight = False
            self._apply_context(ctx)

        def on_err(message):
            if gen != self._ctx_gen:
                return
            self._ctx_inflight = False

        spawn_worker(self, self.client.fetch_playback, on_ok, on_err)

    def _apply_context(self, ctx):
        now = time.monotonic()
        data = ctx if isinstance(ctx, dict) else {}
        context = data.get("context") if isinstance(data.get("context"), dict) else {}
        uri = str(context.get("uri") or "")
        ctype = str(context.get("type") or "").lower()

        # Do not clobber an optimistic label while Spotify updates its state
        if (now < self._optimistic_source_until and self.source_uri
                and uri != self.source_uri):
            return

        if not data:
            if now >= self._optimistic_source_until:
                self._set_source("Playing from Spotify", None, None, None)
            return
        if not uri:
            self._set_source("Playing from Spotify", None, None, None)
            return

        pid = _playlist_id_from_uri(uri)
        liked_playlist_id = self.auth.liked_playlist_id
        is_collection = (
            ":collection" in uri
            or ctype == "collection"
            or uri == "spotify:collection:tracks"
            or (liked_playlist_id and pid == liked_playlist_id)
            or (self.liked_uri and uri == self.liked_uri)
        )
        if is_collection:
            self._set_source("Playing from Liked Songs", "liked",
                             self.liked_uri or uri, None)
            self._note_context_played("__liked__")
            return

        if ctype == "playlist" or pid or ":playlist:" in uri:
            if pid:
                name = self._playlist_name_for_id(pid)
                if name:
                    self._set_source("Playing from " + name, "playlist",
                                     uri, name, playlist_id=pid)
                else:
                    self._set_source("Playing from Playlist", "playlist",
                                     uri, "", playlist_id=pid)
                    self._fetch_playlist_name(pid)
                self._note_context_played(pid)
                return
            self._set_source("Playing from Playlist", "playlist", uri, "")
            return

        if ctype == "album":
            self._set_source("Playing from Album", "other", uri, None)
        elif ctype == "artist":
            self._set_source("Playing from Artist", "other", uri, None)
        elif ctype == "show":
            self._set_source("Playing from Podcast", "other", uri, None)
        else:
            self._set_source("Playing from Spotify", "other", uri, None)

    def _play_uri(self, uri, label, is_liked):
        key = "__liked__" if is_liked else _playlist_id_from_uri(uri)
        self._mark_played(key)
        now = time.monotonic()
        self._optimistic_source_until = now + 6.0
        self._focus_restore_until = now + 45.0
        if is_liked:
            self._set_source("Playing from Liked Songs", "liked", uri, None)
        else:
            self._set_source("Playing from " + label, "playlist", uri, label,
                             playlist_id=_playlist_id_from_uri(uri))
        if mpris_ready():
            self._execute_open(uri)
        else:
            # Spotify is not running: start it hidden in the background and
            # open the playlist as soon as MPRIS comes up.
            self._pending_start_action = ("open", uri)
            self.ensure_spotify()

    def _execute_open(self, uri):
        result = run(["playerctl", "-p", "spotify", "open", uri])
        if result.returncode != 0:
            self._show_tooltip(self.pill, "Could not start that playlist in Spotify")
            return False
        now = time.monotonic()
        self._optimistic_source_until = now + 6.0
        self._focus_restore_until = now + 4.0
        self._suppress_native_soon()
        QTimer.singleShot(450, self.refresh)
        QTimer.singleShot(1300, lambda: self._refresh_playback_context(force=True))
        QTimer.singleShot(2800, lambda: self._refresh_playback_context(force=True))
        QTimer.singleShot(6000, lambda: self._refresh_playback_context(force=True))
        return True

    # ------------------------------------------------------------ likes (heart)
    def _liked_unsupported_message(self):
        if self._item_is_episode:
            return "Podcast episodes can't be saved to Liked Songs"
        if self._item_is_local:
            return "Local files can't be saved to Liked Songs"
        if not self.track_id:
            return "Liked Songs is available for music tracks only"
        return ""

    def _reset_like_for_track(self, tid):
        self._like_gen += 1
        self._like_known = False
        self._like_busy = False
        self.liked = False
        self.liked_track_id = None
        self.heart.liked = False
        self._update_heart_tooltip()
        self._sync_action_widgets()

    def _update_heart_tooltip(self):
        if not self.auth.is_connected():
            text = "Connect Spotify to like songs"
        elif self._like_busy:
            text = "Updating Liked Songs…"
        elif self._liked_unsupported_message():
            text = self._liked_unsupported_message()
        elif self.liked:
            text = "Remove from Liked Songs"
        elif self._like_known:
            text = "Save to Liked Songs"
        else:
            text = "Save to Liked Songs"
        self.heart.setToolTip(text)
        if hasattr(self, "qa_like"):
            self.qa_like.setToolTip(text)

    def _refresh_like_for_track(self, tid):
        self._like_gen += 1
        gen = self._like_gen
        self._like_last_attempt = time.monotonic()
        if not tid or not self.auth.is_connected():
            return

        def on_ok(flag):
            if gen != self._like_gen or self.track_id != tid:
                return
            self.liked = bool(flag)
            self.liked_track_id = tid
            self._like_known = True
            self._like_busy = False
            self.heart.liked = self.liked
            self._update_heart_tooltip()
            self._sync_action_widgets()
            self._refresh_quick_menu_if_open()

        def on_err(message):
            if gen != self._like_gen or self.track_id != tid:
                return
            # Unknown state stays unknown; never invent a filled heart.
            self._like_known = False
            self._like_busy = False
            self._update_heart_tooltip()
            self._sync_action_widgets()

        spawn_worker(self, lambda: self.client.track_is_liked(tid), on_ok, on_err)

    def _toggle_like(self, anchor=None):
        anchor = anchor or self.heart
        self._close_all_overlays()
        if not self.auth.is_connected():
            self._ensure_scopes(SCOPE_LIKE,
                                "Connect Spotify to use Liked Songs.")
            return
        if self.auth.missing_scopes(SCOPE_LIKE):
            self._ensure_scopes(
                SCOPE_LIKE,
                "Liked Songs needs permission to modify your library. "
                "Reconnect once to allow it.",
            )
            return
        tid = self.track_id
        unsupported = self._liked_unsupported_message()
        if unsupported or not tid:
            self._show_tooltip(anchor, unsupported or "No music track is selected")
            return
        if self._like_busy:
            self._show_tooltip(anchor, "Updating Liked Songs…")
            return
        self._like_busy = True
        self._like_gen += 1
        mygen = self._like_gen
        self._like_last_attempt = time.monotonic()
        # If confirmation failed and the visible outline is unconfirmed, a
        # click means "save": PUT is idempotent and we only flip the heart
        # after Spotify confirms the 2xx response.
        target = (not self.liked) if self._like_known else True
        self._update_heart_tooltip()
        self._sync_action_widgets()
        self._refresh_quick_menu_if_open()

        def work():
            self.client.set_track_liked(tid, target)
            return bool(target)

        def on_ok(desired):
            if mygen != self._like_gen or self.track_id != tid:
                return
            self._like_busy = False
            self._like_known = True
            self.liked = bool(desired)
            self.liked_track_id = tid
            self.heart.liked = self.liked
            self._update_heart_tooltip()
            self._sync_action_widgets()
            self._refresh_quick_menu_if_open()
            self._show_tooltip(
                anchor,
                "Added to Liked Songs" if self.liked else "Removed from Liked Songs",
            )

        def on_err(message):
            if mygen != self._like_gen or self.track_id != tid:
                return
            self._like_busy = False
            # No optimistic flip: keep the previously confirmed visible state.
            self._update_heart_tooltip()
            self._sync_action_widgets()
            self._refresh_quick_menu_if_open()
            self._show_tooltip(anchor, message)

        spawn_worker(self, work, on_ok, on_err)

    def _on_heart(self):
        self._toggle_like(self.heart)

    def _sync_action_widgets(self):
        if not hasattr(self, "qa_like"):
            return
        unsupported = bool(self._liked_unsupported_message())
        if self._like_busy:
            like_label = "Updating…"
        elif self.liked:
            like_label = "Unlike"
        else:
            like_label = "Like"
        self.qa_like.set_label(like_label)
        self.qa_like.set_checked(bool(self.liked))
        self.qa_like.set_icon("heart")
        if self._playlist_busy:
            self.qa_new.set_label("Working…")
            self.qa_existing.set_label("Working…")
        else:
            self.qa_new.set_label("New playlist")
            self.qa_existing.set_label("Add to playlist")
        self.qa_like.setToolTip(self.heart.toolTip())
        self.qa_existing.setToolTip(
            "Add the current track to one of your editable playlists"
            if not unsupported else "No savable music track is selected"
        )
        self.qa_new.setToolTip(
            "Create a new private playlist containing the current track"
            if not unsupported else "No savable music track is selected"
        )
        self.qa_open.setToolTip("Open the native Spotify window")
        self.set_lyrics.set_checked(bool(self.lyrics_enabled))
        self.set_lyrics.setToolTip(
            "Hide lyrics" if self.lyrics_enabled else "Show lyrics from LRCLIB"
        )
        self.set_visualizer.set_checked(bool(self.visualizer_enabled))
        if not self.visualizer_enabled:
            vis_tip = "Visualizer is off — click to enable"
        elif self._cava_ok:
            vis_tip = ("Audio-reactive bars from cava using the system audio "
                       "monitor; click to disable")
        else:
            vis_tip = ("Activity bars only — cava audio monitor unavailable; "
                       "click to disable")
        self.set_visualizer.setToolTip(vis_tip)

    def _show_tooltip(self, widget, message):
        try:
            if widget is None or not widget.isVisible():
                widget = self.heart if getattr(self, "heart", None) is not None else self
            pos = widget.mapToGlobal(widget.rect().center())
            pos.setY(pos.y() + 26)
            QToolTip.showText(pos, message, widget, QRect(), 3600)
        except Exception:
            pass

    # ------------------------------------------------- quick actions / menus
    def _quick_main_content(self):
        if not self.auth.is_connected():
            return (
                ["Connect Spotify to like tracks and add them to playlists."],
                [{"kind": "connect", "label": "Connect Spotify…",
                  "icon": "spotify"}],
            )
        messages = []
        unsupported = self._liked_unsupported_message()
        if unsupported:
            messages.append(unsupported + ".")
        if self._playlist_edit_missing():
            messages.append("Playlist editing needs a one-time Spotify reconnect.")
        if self._like_busy:
            like_label = "Updating Liked Songs…"
        elif self.liked:
            like_label = "Remove from Liked Songs"
        else:
            like_label = "Save to Liked Songs"
        rows = [
            {"kind": "like", "label": like_label, "icon": "heart",
             "heart_filled": bool(self.liked),
             "disabled": bool(unsupported) or self._like_busy},
            {"kind": "new", "label": "Add to new playlist…", "icon": "plus",
             "disabled": bool(unsupported) or self._playlist_busy},
            {"kind": "existing", "label": "Add to existing playlist…",
             "icon": "note",
             "disabled": bool(unsupported) or self._playlist_busy},
        ]
        return messages, rows

    def _playlist_edit_missing(self):
        return bool(self.auth.is_connected()
                    and self.auth.missing_scopes(SCOPE_PLAYLIST_EDIT))

    def _position_quick_menu(self):
        w = self.quick_menu.width()
        h = self.quick_menu.height()
        kind, pos = self._quick_anchor
        if kind == "cursor" and pos is not None:
            x = pos[0] - 14
            y = pos[1] + 8
        else:
            x = self.more_btn.x() + self.more_btn.width() - w + 14
            y = self.more_btn.y() + self.more_btn.height() + 5
        min_x = 30
        max_x = max(min_x, WINDOW_W - 30 - w)
        min_y = PANEL_Y + 10
        max_y = max(min_y, self.height() - 28 - h)
        x = max(min_x, min(max_x, x))
        y = max(min_y, min(max_y, y))
        self.quick_menu.move(int(x), int(y))

    def _open_quick_menu_at(self, cursor_pos=None):
        self._close_menu()
        self._close_device_menu()
        self._quick_anchor = (("cursor", (cursor_pos.x(), cursor_pos.y()))
                              if cursor_pos is not None else ("button", None))
        messages, rows = self._quick_main_content()
        self.quick_menu.set_main(rows, messages)
        self._position_quick_menu()
        self.quick_menu.show()
        self.quick_menu.raise_()
        self.more_btn.active = True
        self.more_btn.update()
        self._install_app_filter()

    def _on_more_clicked(self):
        if self.quick_menu.isVisible():
            self._close_quick_menu()
            return
        self._open_quick_menu_at(None)

    def _show_quick_main(self):
        messages, rows = self._quick_main_content()
        self.quick_menu.set_main(rows, messages)
        if not self.quick_menu.isVisible():
            self._close_menu()
            self._close_device_menu()
            self.quick_menu.show()
            self.more_btn.active = True
            self.more_btn.update()
        self._position_quick_menu()
        self.quick_menu.raise_()
        self._install_app_filter()

    def _refresh_quick_menu_if_open(self):
        if not hasattr(self, "quick_menu") or not self.quick_menu.isVisible():
            return
        if self.quick_menu._view == "playlists":
            self._refresh_quick_picker_if_open()
            return
        messages, rows = self._quick_main_content()
        self.quick_menu.set_main(rows, messages)
        self._position_quick_menu()
        self.quick_menu.raise_()

    def _editable_playlists(self):
        me = (self.auth.user or {}).get("id")
        if not me:
            return []
        editable = [p for p in (self.playlists or [])
                    if p.get("owner_id") == me or p.get("collaborative")]
        recent_index = {k: i for i, k in enumerate(self._recent_playlists)}
        return sorted(editable, key=lambda p: recent_index.get(p.get("id"), 10 ** 6))

    def _quick_picker_content(self):
        if not self.auth.is_connected():
            return (
                ["Connect Spotify to add tracks to playlists."],
                [{"kind": "connect", "label": "Connect Spotify…",
                  "icon": "spotify"}],
            )
        messages = []
        rows = []
        if self.playlists is None:
            if self.playlists_state == "error":
                messages.append("Couldn't load playlists: %s"
                                % (self.playlists_error or "unknown error"))
                rows.append({"kind": "playlist_retry", "label": "Retry",
                             "icon": "retry"})
            else:
                messages.append("Loading your playlists…")
        else:
            for item in self._editable_playlists():
                rows.append({"kind": "choose_playlist", "id": item["id"],
                             "label": item["name"], "icon": "note"})
            if not rows:
                messages.append(
                    "No editable playlists yet. Choose “Add to new playlist…” "
                    "to create one."
                )
        if self._playlist_edit_missing():
            messages.append(
                "Playlist editing needs a one-time reconnect — you'll be "
                "prompted when you pick a playlist."
            )
        return messages, rows

    def _populate_quick_picker(self):
        messages, rows = self._quick_picker_content()
        self.quick_menu.set_playlists(rows, messages)
        self._position_quick_menu()
        self.quick_menu.raise_()

    def _refresh_quick_picker_if_open(self):
        if not hasattr(self, "quick_menu") or not self.quick_menu.isVisible():
            return
        if self.quick_menu._view != "playlists":
            return
        self._populate_quick_picker()

    def _show_existing_playlist_picker(self, ensure_open=False):
        self._close_menu()
        self._close_device_menu()
        if ensure_open or not self.quick_menu.isVisible():
            self._quick_anchor = ("button", None)
        self._populate_quick_picker()
        if not self.quick_menu.isVisible():
            self.quick_menu.show()
            self.more_btn.active = True
            self.more_btn.update()
        self.quick_menu.raise_()
        self._install_app_filter()
        if not self.auth.is_connected():
            return
        now = time.time()
        if self.playlists is None and self.playlists_state != "loading":
            self.load_playlists(force=True)
        elif (self.playlists is not None
              and self.playlists_loaded_at
              and now - self.playlists_loaded_at > 60.0
              and self.playlists_state != "loading"):
            self.load_playlists(force=True)

    def _on_quick_existing_from_expanded(self):
        self._close_all_overlays()
        if not self.auth.is_connected():
            self._ensure_scopes(SCOPE_PLAYLIST_EDIT,
                                "Connect Spotify to add tracks to playlists.")
            return
        unsupported = self._liked_unsupported_message()
        if unsupported or not self.track_id:
            self._show_tooltip(self.qa_existing,
                               unsupported or "No music track is selected")
            return
        if self._playlist_busy:
            self._show_tooltip(self.qa_existing, "Playlist action in progress…")
            return
        self._show_existing_playlist_picker(ensure_open=True)

    def _on_quick_activated(self, kind, playlist_id, label):
        if kind == "like":
            anchor = self.qa_like if self.expanded else self.more_btn
            if self._like_busy:
                self._show_tooltip(anchor, "Updating Liked Songs…")
                self._close_quick_menu()
                return
            unsupported = self._liked_unsupported_message()
            if unsupported:
                self._close_quick_menu()
                self._show_tooltip(anchor, unsupported)
                return
            self._close_quick_menu()
            self._toggle_like(anchor)
        elif kind == "new":
            self._close_quick_menu()
            self._on_new_playlist()
        elif kind == "existing":
            unsupported = self._liked_unsupported_message()
            if unsupported:
                self._show_tooltip(self.more_btn, unsupported)
                self._close_quick_menu()
                return
            if self._playlist_busy:
                self._show_tooltip(self.more_btn, "Playlist action in progress…")
                return
            self._show_existing_playlist_picker()
        elif kind == "connect":
            self._close_quick_menu()
            self.open_auth_dialog(
                "Connect Spotify to like tracks and add them to playlists.")
        elif kind == "playlist_retry":
            self.load_playlists(force=True)
            self._refresh_quick_picker_if_open()
        elif kind == "choose_playlist":
            self._close_quick_menu()
            self._add_to_existing_playlist(playlist_id, label)

    def _action_anchor(self):
        if self.expanded:
            return self.qa_new
        return self.more_btn

    def _on_new_playlist(self):
        self._close_all_overlays()
        if not self.auth.is_connected():
            self._ensure_scopes(
                SCOPE_PLAYLIST_EDIT,
                "Connect Spotify to create playlists and add tracks.",
            )
            return
        unsupported = self._liked_unsupported_message()
        if unsupported or not self.track_id:
            self._show_tooltip(self._action_anchor(),
                               unsupported or "No music track is selected")
            return
        if self._playlist_busy:
            self._show_tooltip(self._action_anchor(), "Playlist action in progress…")
            return

        def proceed():
            self._prompt_new_playlist()

        self._ensure_scopes(
            SCOPE_PLAYLIST_EDIT,
            "Creating playlists needs permission to edit your playlists. "
            "Reconnect once to allow it.",
            proceed,
        )

    def _prompt_new_playlist(self):
        unsupported = self._liked_unsupported_message()
        tid = self.track_id
        if unsupported or not tid:
            self._show_tooltip(self._action_anchor(),
                               unsupported or "No music track is selected")
            return
        if self._playlist_busy:
            self._show_tooltip(self._action_anchor(), "Playlist action in progress…")
            return
        title = self.track_title or "this track"
        dlg = TextInputDialog(
            self,
            "New Private Playlist",
            "Create a new private playlist containing “%s”." % title,
            "Playlist name",
            "Create playlist",
        )
        if dlg.exec_() != QDialog.Accepted:
            if self.isVisible():
                self.activateWindow()
            return
        name = dlg.value().strip()
        if self.isVisible():
            self.activateWindow()
        if not name:
            return
        self._create_playlist_with_track(name, tid, title)

    def _set_playlist_busy(self, busy):
        self._playlist_busy = bool(busy)
        self._sync_action_widgets()
        self._refresh_quick_menu_if_open()

    def _create_playlist_with_track(self, name, tid, track_title):
        if self._playlist_busy:
            return
        me = (self.auth.user or {}).get("id")
        if not self.auth.is_connected() or not me:
            self._ensure_scopes(
                SCOPE_PLAYLIST_EDIT,
                "Connect Spotify to create playlists and add tracks.",
            )
            return
        self._set_playlist_busy(True)

        def work():
            created = self.client.create_playlist(me, name)
            # Only report success after the add-track request is also confirmed.
            try:
                self.client.add_track_to_playlist(created["id"], tid)
            except SpotifyError as exc:
                raise SpotifyAPIError(
                    getattr(exc, "status", 400),
                    "Created “%s”, but adding the track failed: %s"
                    % (created.get("name") or name, exc),
                )
            return created

        def on_ok(created):
            self._set_playlist_busy(False)
            if isinstance(self.playlists, list):
                if not any(p.get("id") == created.get("id") for p in self.playlists):
                    self.playlists.append(created)
                self._apply_source_from_lists()
                self._refresh_menu_if_open()
            self._refresh_quick_menu_if_open()
            self._show_tooltip(
                self._action_anchor(),
                "Created “%s” and added “%s”" % (created.get("name") or name,
                                                track_title),
            )
            QTimer.singleShot(1500, lambda: self.load_playlists(force=True))

        def on_err(message):
            self._set_playlist_busy(False)
            self._show_tooltip(self._action_anchor(), message)

        spawn_worker(self, work, on_ok, on_err)

    def _add_to_existing_playlist(self, playlist_id, playlist_name):
        self._close_all_overlays()
        unsupported = self._liked_unsupported_message()
        tid = self.track_id
        if unsupported or not tid:
            self._show_tooltip(self._action_anchor(),
                               unsupported or "No music track is selected")
            return
        if self._playlist_busy:
            self._show_tooltip(self._action_anchor(), "Playlist action in progress…")
            return
        title = self.track_title or "this track"
        target_name = playlist_name or "playlist"

        def proceed():
            if self._playlist_busy:
                return
            if self.track_id != tid:
                self._show_tooltip(self._action_anchor(),
                                   "The track changed before it could be added")
                return
            self._set_playlist_busy(True)

            def work():
                self.client.add_track_to_playlist(playlist_id, tid)
                return True

            def on_ok(_res):
                self._set_playlist_busy(False)
                self._show_tooltip(
                    self._action_anchor(),
                    "Added “%s” to “%s”" % (title, target_name),
                )

            def on_err(message):
                self._set_playlist_busy(False)
                self._show_tooltip(self._action_anchor(), message)

            spawn_worker(self, work, on_ok, on_err)

        if not self.auth.is_connected():
            self._ensure_scopes(
                SCOPE_PLAYLIST_EDIT,
                "Connect Spotify to add tracks to playlists.",
                proceed,
            )
            return
        self._ensure_scopes(
            SCOPE_PLAYLIST_EDIT,
            "Adding tracks to playlists needs permission to edit playlists. "
            "Reconnect once to allow it.",
            proceed,
        )

    # ------------------------------------------------------- Spotify Connect
    def _device_rows(self):
        rows = []
        for dev in (self._devices or []):
            rows.append({
                "kind": "device",
                "id": dev.get("id") or "",
                "name": dev.get("name") or "Unknown device",
                "type": dev.get("type") or "Device",
                "active": bool(dev.get("is_active")),
                "restricted": bool(dev.get("is_restricted")),
            })
        return rows

    def _show_device_menu_content(self):
        if not self.auth.is_connected():
            self.device_menu.set_content(
                [{"kind": "connect", "label": "Connect Spotify…"}],
                ["Connect Spotify to list and switch Connect devices."],
                loading=False,
            )
        else:
            rows = self._device_rows()
            messages = []
            if self.devices_state == "loading":
                if not rows:
                    messages.append("Looking for Spotify Connect devices…")
            elif self.devices_state == "error":
                messages.append("Couldn't list devices: %s"
                                % (self.devices_error or "unknown error"))
            elif self.devices_state == "ready" and not rows:
                messages.append("No Spotify Connect devices are available right now.")
            elif self.devices_state == "idle":
                messages.append("Fetching devices…")
            if self.auth.missing_scopes(SCOPE_DEVICE_TRANSFER) and (
                    rows or self.devices_state in ("ready", "loading")):
                messages.append(
                    "Switching devices needs a one-time reconnect for "
                    "playback-control permission."
                )
            self.device_menu.set_content(
                rows, messages, loading=(self.devices_state == "loading"))
        if self.device_menu.isVisible():
            self._position_device_menu()
            self.device_menu.raise_()

    def _position_device_menu(self):
        w = self.device_menu.width()
        h = self.device_menu.height()
        x = self.device_btn.x() + self.device_btn.width() - w + 12
        y = self.device_btn.y() + self.device_btn.height() + 6
        min_x = 30
        max_x = max(min_x, WINDOW_W - 30 - w)
        min_y = PANEL_Y + 10
        max_y = max(min_y, self.height() - 28 - h)
        x = max(min_x, min(max_x, x))
        y = max(min_y, min(max_y, y))
        self.device_menu.move(int(x), int(y))

    def _toggle_device_menu(self):
        if self.device_menu.isVisible():
            self._close_device_menu()
            return
        self._close_menu()
        self._close_quick_menu()
        self._show_device_menu_content()
        self._position_device_menu()
        self.device_menu.show()
        self.device_menu.raise_()
        self.device_btn.active = True
        self.device_btn.update()
        self._install_app_filter()
        if self.auth.is_connected() and self.devices_state != "loading":
            self._load_devices()

    def _load_devices(self):
        if not self.auth.is_connected():
            self._devices = None
            self.devices_state = "idle"
            self.devices_error = ""
            self._show_device_menu_content()
            return
        if self.devices_state == "loading":
            return
        self._devices_gen += 1
        gen = self._devices_gen
        self.devices_state = "loading"
        self.devices_error = ""
        self._show_device_menu_content()

        def on_ok(devices):
            if gen != self._devices_gen:
                return
            self._devices = list(devices or [])
            self.devices_state = "ready"
            self.devices_error = ""
            self._show_device_menu_content()

        def on_err(message):
            if gen != self._devices_gen:
                return
            self.devices_state = "error"
            self.devices_error = message
            if self.devices is None:
                self._devices = None
            self._show_device_menu_content()

        spawn_worker(self, self.client.fetch_devices, on_ok, on_err)

    def _on_device_chosen(self, device_id, name):
        self._close_device_menu()
        if not device_id:
            return
        if self._device_transfer_pending:
            self._show_tooltip(self.device_btn, "A device switch is already in progress…")
            return

        def proceed():
            if self._device_transfer_pending:
                return
            self._device_transfer_pending = device_id

            def work():
                self.client.transfer_playback(device_id)
                return True

            def on_ok(_res):
                if self._device_transfer_pending != device_id:
                    return
                self._device_transfer_pending = None
                self._show_tooltip(self.device_btn,
                                   "Playback transferred to %s" % name)
                QTimer.singleShot(600, self.refresh)
                QTimer.singleShot(1400, self._load_devices)
                QTimer.singleShot(1600,
                                  lambda: self._refresh_playback_context(force=True))

            def on_err(message):
                if self._device_transfer_pending != device_id:
                    return
                self._device_transfer_pending = None
                self._show_tooltip(
                    self.device_btn,
                    "Couldn't switch to %s: %s" % (name, message),
                )

            spawn_worker(self, work, on_ok, on_err)

        self._ensure_scopes(
            SCOPE_DEVICE_TRANSFER,
            "Switching Spotify Connect devices needs permission to control "
            "playback. Reconnect once to allow it.",
            proceed,
        )

    def _on_device_open_spotify(self):
        self._close_device_menu()
        self.open_native()

    def _on_device_connect(self):
        self._close_device_menu()
        self.open_auth_dialog(
            "Connect Spotify to list and switch Connect devices.")

    # ---------------------------------------------------- artwork theming
    def _apply_accent_live(self, color):
        self.accent = QColor(color)
        for child in self.findChildren(QWidget):
            setter = getattr(child, "set_accent", None)
            if callable(setter):
                try:
                    setter(self.accent)
                except Exception:
                    pass
        self.update()

    def _render_theme_background(self, palette, blur_pixmap, panel_h=None):
        ph = self._panel_h if panel_h is None else panel_h
        return render_background(
            WINDOW_W, ph + 56, PANEL_X, PANEL_Y,
            palette=palette, blur_pixmap=blur_pixmap, panel_h=ph,
        )

    def _set_art_theme(self, url, pixmap):
        if not url or pixmap is None or pixmap.isNull():
            self._apply_fallback_theme()
            return
        cached = self._theme_cache.get(url)
        if cached is None:
            try:
                palette = extract_palette(pixmap)
            except Exception:
                palette = neutral_palette()
            try:
                blur = blur_artwork(pixmap)
            except Exception:
                blur = None
            self._theme_cache[url] = (copy_palette(palette), blur)
            if len(self._theme_cache) > 20:
                try:
                    self._theme_cache.pop(next(iter(self._theme_cache)))
                except Exception:
                    pass
        else:
            palette, blur = cached
        self._start_theme_transition(palette, blur)

    def _apply_fallback_theme(self):
        target = neutral_palette()
        if (not self._theme_timer.isActive()
                and self._blur_pixmap is None
                and self._theme_to == target):
            return
        self._start_theme_transition(target, None)

    def _start_theme_transition(self, palette, blur_pixmap):
        palette = copy_palette(palette or neutral_palette())
        if (not self._theme_timer.isActive()
                and self._display_palette == palette
                and self._blur_pixmap is blur_pixmap):
            return
        new_bg = self._render_theme_background(palette, blur_pixmap)
        if self._bg is None:
            self._bg = self._render_theme_background(
                neutral_palette(), None)
        self._theme_from = copy_palette(self._display_palette)
        self._theme_to = copy_palette(palette)
        self._theme_from_blur = self._blur_pixmap
        self._theme_to_blur = blur_pixmap
        self._blur_pixmap = blur_pixmap
        self._bg_old = self._bg
        self._bg_new = new_bg
        self._bg = new_bg
        self._bg_blend = 0.0
        self._theme_started = time.monotonic()
        self._theme_timer.start()
        self.update()

    def _on_theme_tick(self):
        elapsed = (time.monotonic() - self._theme_started) / self._theme_duration
        t = max(0.0, min(1.0, elapsed))
        # smoothstep easing
        eased = t * t * (3.0 - 2.0 * t)
        pal = lerp_palette(self._theme_from, self._theme_to, eased)
        self._display_palette = pal
        self._bg_blend = eased
        self._apply_accent_live(pal["primary"])
        if t >= 1.0:
            self._theme_timer.stop()
            self._display_palette = copy_palette(self._theme_to)
            self._blur_pixmap = self._theme_to_blur
            self._bg_old = None
            self._bg_new = None
            self._bg_blend = 1.0
            self._apply_accent_live(self._display_palette["primary"])
        self.update()

    # ------------------------------------------------------------- visualizer
    def _ensure_cava_feed(self):
        if self._cava_feed is None:
            self._cava_feed = CavaFeed(Visualizer.BARS, self)
            self._cava_feed.levels.connect(self._on_cava_levels)
            self._cava_feed.stateChanged.connect(self._on_cava_state)
        return self._cava_feed

    def _sync_cava_feed(self):
        if self.isVisible() and self.visualizer_enabled and self.playing:
            feed = self._ensure_cava_feed()
            if feed._proc is None and time.monotonic() < self._cava_retry_after:
                return
            feed.start()
        else:
            if self._cava_feed is not None:
                self._cava_feed.stop()
            self._cava_latest = None
            if self._cava_ok:
                self._cava_ok = False
                if hasattr(self, "set_visualizer"):
                    self._sync_action_widgets()
                self.update()

    def _on_cava_levels(self, levels):
        try:
            self._cava_latest = list(levels)[:Visualizer.BARS]
            self._cava_last_at = time.monotonic()
        except Exception:
            pass

    def _on_cava_state(self, state):
        ok = (state == "ok")
        if ok:
            self._cava_retry_after = 0.0
        else:
            self._cava_retry_after = time.monotonic() + 8.0
        if ok != self._cava_ok:
            self._cava_ok = ok
            self._sync_action_widgets()
            self.update()

    def _on_viz_tick(self):
        if not self.isVisible() or not self.visualizer_enabled:
            return
        n = Visualizer.BARS
        levels = self._viz_levels
        if self.playing:
            real = (self._cava_ok and self._cava_latest is not None
                    and len(self._cava_latest) >= n
                    and time.monotonic() - self._cava_last_at < 1.0)
            if real:
                for i in range(n):
                    target = math.pow(max(0.0, min(1.0, float(self._cava_latest[i]))),
                                      0.72) * 1.18
                    target = max(0.0, min(1.0, target))
                    levels[i] = levels[i] * 0.45 + target * 0.55
            else:
                if ((self._cava_feed is None or self._cava_feed._proc is None)
                        and time.monotonic() >= self._cava_retry_after):
                    self._sync_cava_feed()
                self._viz_phase += 0.22
                t = self._viz_phase
                seed = sum(ord(c) for c in (self.track_title or "spotify")) % 997
                for i in range(n):
                    env = 0.42 + 0.28 * math.sin(t * 0.73 + seed * 0.031)
                    wobble = (math.sin(t * 1.9 + i * 0.57 + seed) * 0.16
                              + math.sin(t * 3.1 + i * 0.21) * 0.09)
                    center_bias = 0.55 + 0.45 * math.sin(math.pi * (i + 0.5) / n)
                    lv = max(0.04, min(0.9, (env + wobble) * center_bias))
                    levels[i] = levels[i] * 0.35 + lv * 0.65
            self.visualizer.set_real_feed(real)
            self.visualizer.set_levels(levels)
        else:
            new_levels = [(lv * 0.68 if lv > 0.035 else 0.0) for lv in levels]
            if new_levels != levels:
                self._viz_levels = new_levels
                self.visualizer.set_levels(new_levels)
            self.visualizer.set_real_feed(False)

    def _toggle_visualizer(self):
        self._close_all_overlays()
        self.visualizer_enabled = not self.visualizer_enabled
        self._save_playlist_state()
        self._update_feature_widgets()
        self._sync_cava_feed()
        self.update()

    # --------------------------------------------------------- lyrics / layout
    def _panel_height(self):
        if self.expanded:
            return EXPANDED_PANEL_H
        if self.lyrics_enabled:
            return LYRICS_PANEL_H
        return PANEL_H

    def _update_feature_widgets(self):
        if not hasattr(self, "expand_btn"):
            return
        self.expand_btn.kind = "collapse" if self.expanded else "expand"
        self.expand_btn.active = bool(self.expanded)
        self.expand_btn.setToolTip(
            "Return to compact mode" if self.expanded
            else "Expand details & settings"
        )
        self.expand_btn.update()
        self.lyrics_btn.active = bool(self.lyrics_enabled)
        self.lyrics_btn.setToolTip(
            "Hide lyrics" if self.lyrics_enabled else "Show lyrics"
        )
        self.lyrics_btn.update()
        for widget in getattr(self, "_expanded_widgets", []):
            widget.setVisible(bool(self.expanded))
        if hasattr(self, "visualizer"):
            self.visualizer.setVisible(bool(self.visualizer_enabled))
            self.visualizer.set_playing(bool(self.playing))
        self._sync_action_widgets()

    def _apply_layout_mode(self):
        new_h = self._panel_height()
        new_window_h = new_h + 56
        was_visible = self.isVisible()
        old_pos = self.pos()
        self._close_all_overlays()
        self._panel_h = new_h
        # If a theme cross-fade was in flight, snap cleanly to its target so
        # the resized background is rendered with the correct palette/blur.
        if self._theme_timer.isActive():
            self._theme_timer.stop()
            self._display_palette = copy_palette(self._theme_to)
            self._blur_pixmap = self._theme_to_blur
        self._theme_from = copy_palette(self._display_palette)
        self._theme_to = copy_palette(self._display_palette)
        self._bg_old = None
        self._bg_new = None
        self._bg_blend = 1.0
        self.setFixedSize(WINDOW_W, new_window_h)
        self._bg = self._render_theme_background(
            self._display_palette, self._blur_pixmap)
        self._apply_accent_live(self._display_palette["primary"])
        self._update_feature_widgets()
        if was_visible:
            self.show()
            try:
                screen = QApplication.desktop().availableGeometry(self)
                x = max(screen.left(),
                        min(old_pos.x(), screen.left() + max(0, screen.width() - WINDOW_W)))
                y = max(screen.top(),
                        min(old_pos.y(), screen.top() + max(0, screen.height() - new_window_h)))
                self.move(int(x), int(y))
            except Exception:
                pass
            self.raise_()
            self.activateWindow()
            self.apply_window_rules()
        self.update()

    def _toggle_lyrics(self):
        self._close_all_overlays()
        self.lyrics_enabled = not self.lyrics_enabled
        self._lyrics_scroll = 0
        if self.lyrics_enabled:
            self._ensure_lyrics_loaded()
        else:
            self._lyrics_gen += 1
        if self.expanded:
            self._update_feature_widgets()
            self.update()
        else:
            self._apply_layout_mode()

    def _toggle_expanded(self):
        self._close_all_overlays()
        if not self.expanded:
            self.expanded = True
            self.lyrics_enabled = True
            self._lyrics_scroll = 0
            self._ensure_lyrics_loaded()
        else:
            self.expanded = False
            self.lyrics_enabled = False
            self._lyrics_scroll = 0
            self._lyrics_gen += 1
            self._lyrics_state = "idle"
            self._lyrics_lines = []
            self._lyrics_plain = []
            self._lyrics_message = ""
            self._lyrics_key = None
            self._lyrics_active_idx = -999
        self._apply_layout_mode()

    def _lyrics_placeholder_artist(self):
        artist = (self.artist_text or "").strip().upper()
        return artist in ("", "CONNECTING TO PLAYER", "WAITING FOR MPRIS",
                          "CONNECTED", "MPRIS CONNECTION FAILED",
                          "PRESS HUD SHORTCUT TO START", "UNKNOWN ARTIST")

    def _lyrics_is_placeholder(self):
        title = (self.track_title or "").strip()
        return (not title or title in ("Starting Spotify…", "Spotify is not connected",
                                       "Spotify did not respond", "Nothing playing")
                or self._lyrics_placeholder_artist())

    def _lyrics_key_for_current(self):
        return (
            (self.track_title or "").strip(),
            (self.artist_text or "").strip(),
            (self.album_text or "").strip(),
            int(self.length_us or 0),
            bool(self._item_is_episode),
            bool(self._item_is_local),
        )

    def _apply_lyrics_result(self, result, key):
        if not self.lyrics_enabled or key != self._lyrics_key_for_current():
            return
        result = result if isinstance(result, dict) else {
            "status": "error", "lines": [], "plain_lines": [],
            "message": "Lyrics unavailable.", "source": "LRCLIB",
        }
        self._lyrics_state = str(result.get("status") or "error")
        self._lyrics_lines = list(result.get("lines") or [])
        self._lyrics_plain = list(result.get("plain_lines") or [])
        self._lyrics_message = str(result.get("message") or "")
        self._lyrics_source = str(result.get("source") or "")
        self._lyrics_scroll = 0
        self._lyrics_active_idx = -999
        self._lyrics_key = key
        self.update()

    def _ensure_lyrics_loaded(self, force=False):
        if not self.lyrics_enabled:
            return
        key = self._lyrics_key_for_current()
        if not force and key in self._lyrics_cache:
            self._lyrics_gen += 1
            self._apply_lyrics_result(self._lyrics_cache[key], key)
            return
        self._lyrics_gen += 1
        gen = self._lyrics_gen
        self._lyrics_key = key
        self._lyrics_scroll = 0
        self._lyrics_active_idx = -999
        self._lyrics_lines = []
        self._lyrics_plain = []
        self._lyrics_message = ""
        if self._item_is_episode or self._item_is_local:
            self._apply_lyrics_result({
                "status": "unavailable", "lines": [], "plain_lines": [],
                "message": "Podcast episodes and local files don't have lyrics here.",
                "source": "",
            }, key)
            return
        if self._lyrics_is_placeholder():
            self._apply_lyrics_result({
                "status": "unavailable", "lines": [], "plain_lines": [],
                "message": "Lyrics need a music track with title and artist.",
                "source": "",
            }, key)
            return
        title = self.track_title.strip()
        artist = self.artist_text.strip()
        album = self.album_text.strip()
        duration = (self.length_us / 1_000_000.0) if self.length_us > 0 else None
        self._lyrics_state = "loading"
        self.update()

        def on_ok(result):
            if gen != self._lyrics_gen:
                return
            if not isinstance(result, dict):
                result = {"status": "error", "lines": [], "plain_lines": [],
                          "message": "Lyrics service returned an invalid response.",
                          "source": "LRCLIB"}
            status = str(result.get("status") or "error")
            if status != "error":
                self._lyrics_cache[key] = result
                if len(self._lyrics_cache) > 16:
                    try:
                        self._lyrics_cache.pop(next(iter(self._lyrics_cache)))
                    except Exception:
                        pass
            if self.lyrics_enabled and key == self._lyrics_key_for_current():
                self._apply_lyrics_result(result, key)

        def on_err(message):
            if gen != self._lyrics_gen:
                return
            if self.lyrics_enabled and key == self._lyrics_key_for_current():
                self._apply_lyrics_result({
                    "status": "error", "lines": [], "plain_lines": [],
                    "message": message or "Lyrics service unavailable.",
                    "source": "LRCLIB",
                }, key)

        spawn_worker(
            self,
            lambda: fetch_lyrics(title, artist, album, duration),
            on_ok, on_err,
        )

    def _on_lyrics_state_for_track(self):
        if self.lyrics_enabled:
            self._ensure_lyrics_loaded()
        else:
            self._lyrics_gen += 1
            self._lyrics_state = "idle"
            self._lyrics_lines = []
            self._lyrics_plain = []
            self._lyrics_message = ""
            self._lyrics_key = None
            self._lyrics_active_idx = -999

    # ------------------------------------------------------------- transport
    def command(self, action):
        if not mpris_ready():
            if not self.start_timer.isActive():
                self._pending_start_action = ("cmd", action)
                self._focus_restore_until = time.monotonic() + 45.0
                self.ensure_spotify()
            return
        run(["playerctl", "-p", "spotify", action])

    def _on_prev(self):
        self._close_menu()
        self.command("previous")
        QTimer.singleShot(300, self.refresh)

    def _on_next(self):
        self._close_menu()
        self.command("next")
        QTimer.singleShot(300, self.refresh)

    def _on_playpause(self):
        self._close_menu()
        self.command("play-pause")
        QTimer.singleShot(250, self.refresh)

    def _shuffle_tooltip(self):
        state = "On" if self.shuffle else "Off"
        return ("Shuffle: %s\nSmart Shuffle can only be enabled in the Spotify app"
                % state)

    def _on_shuffle(self):
        self._close_menu()
        target = not self.shuffle
        result = run(["playerctl", "-p", "spotify", "shuffle",
                      "On" if target else "Off"])
        if result.returncode == 0:
            self.shuffle = target
            self.shuffle_btn.active = target
            self.shuffle_btn.smart = False
            self.shuffle_btn.setToolTip(self._shuffle_tooltip())
        QTimer.singleShot(280, self.refresh)

    def _loop_tooltip(self, mode):
        return {"None": "Repeat: Off", "Playlist": "Repeat: All",
                "Track": "Repeat: One"}.get(mode, "Repeat: Off")

    def _on_repeat(self):
        self._close_menu()
        order = ["None", "Playlist", "Track"]
        current = self.loop if self.loop in order else "None"
        nxt = order[(order.index(current) + 1) % len(order)]
        result = run(["playerctl", "-p", "spotify", "loop", nxt])
        if result.returncode == 0:
            self.loop = nxt
            self.repeat_btn.active = nxt != "None"
            self.repeat_btn.secondary = (nxt == "Track")
            self.repeat_btn.setToolTip(self._loop_tooltip(nxt))
        QTimer.singleShot(280, self.refresh)

    # -------------------------------------------------------------- seek/vol
    def _on_seek_preview(self, frac):
        if self.length_us > 0:
            self._seek_preview_text = _format_time(frac * self.length_us)
            self.update()

    def _on_seek_requested(self, frac):
        self._seek_preview_text = None
        if self.length_us <= 0:
            self.seek.set_value(0.0)
            self.update()
            return
        target_us = frac * self.length_us
        secs = target_us / 1_000_000.0
        result = run(["playerctl", "-p", "spotify", "position", "%.3f" % secs])
        now = time.monotonic()
        if result.returncode == 0:
            self.pos_us = int(target_us)
            self._pos_stamp = now
            self._seek_settle_until = now + 1.0
            self._current_text = _format_time(target_us)
            QTimer.singleShot(450, self.refresh)
        self.update()

    def _on_volume_changed(self, frac):
        self.volume = float(frac)
        self.volume_btn.muted = self.volume <= 0.001
        self._pending_vol = float(frac)
        now = time.monotonic()
        remaining = 0.09 - (now - self._last_vol_cmd)
        if remaining <= 0.006:
            self._flush_volume()
        elif not self._vol_timer.isActive():
            self._vol_timer.start(int(max(1.0, remaining * 1000.0)))

    def _on_volume_released(self):
        if self._pending_vol is not None:
            self._flush_volume()

    def _flush_volume(self):
        self._vol_timer.stop()
        if self._pending_vol is None:
            return
        val = self._pending_vol
        self._pending_vol = None
        result = run(["playerctl", "-p", "spotify", "volume", "%.3f" % val])
        now = time.monotonic()
        self._last_vol_cmd = now
        if result.returncode == 0:
            self._vol_settle_until = now + 0.8

    def _on_volume_icon(self):
        self._close_menu()
        if self.volume > 0.001:
            self._vol_before_mute = self.volume
            target = 0.0
        else:
            target = self._vol_before_mute if self._vol_before_mute > 0.01 else 0.65
        self.volume = target
        self.vol_slider.set_value(target)
        self.volume_btn.muted = target <= 0.001
        self._pending_vol = target
        self._flush_volume()
        QTimer.singleShot(650, self.refresh)

    # --------------------------------------------------------------- artwork
    def _fetch_art(self, url):
        if url.startswith("file://"):
            pm = QPixmap(url[7:])
            if url == self.art_url:
                if not pm.isNull():
                    self.art.set_image(pm)
                    self._set_art_theme(url, pm)
                else:
                    self.art.set_image(None)
                    self._apply_fallback_theme()
            return
        if self._art_reply is not None:
            try:
                self._art_reply.abort()
            except Exception:
                pass
        req = QNetworkRequest(QUrl(url))
        req.setHeader(QNetworkRequest.UserAgentHeader, "wubby/3.0")
        reply = self.network.get(req)

        def done(r=reply, u=url):
            data = bytes(r.readAll())
            pm = QPixmap()
            ok = bool(data) and pm.loadFromData(data) and not pm.isNull()
            if u == self.art_url:
                if ok:
                    self.art.set_image(pm)
                    self._set_art_theme(u, pm)
                else:
                    self.art.set_image(None)
                    self._apply_fallback_theme()
            if self._art_reply is r:
                self._art_reply = None
            r.deleteLater()

        reply.finished.connect(done)
        self._art_reply = reply

    # --------------------------------------------------- native window policy
    def _guard_native_window(self):
        if self._native_exposed or not self.isVisible():
            return
        if spotify_running():
            self._hide_native_if_background()

    def _hide_native_if_background(self):
        if self._native_exposed:
            return
        hid = hide_spotify()
        if (hid and self.isVisible()
                and time.monotonic() < self._focus_restore_until):
            # OpenUri steals focus for a moment before we hide the native
            # window again; hand keyboard focus straight back to the HUD.
            self.activateWindow()

    def _suppress_tick(self):
        if self._native_exposed or not self.isVisible():
            self._suppress_until = 0.0
            self._native_suppress_timer.stop()
            return
        self._hide_native_if_background()
        now = time.monotonic()
        if now >= self._suppress_until:
            self._native_suppress_timer.stop()
        elif now >= self._suppress_fast_until:
            self._native_suppress_timer.setInterval(90)

    def _start_suppression(self, duration_ms=1800):
        if self._native_exposed:
            return
        self._hide_native_if_background()
        now = time.monotonic()
        self._suppress_until = max(
            self._suppress_until, now + max(0.05, duration_ms / 1000.0))
        self._suppress_fast_until = max(
            self._suppress_fast_until,
            now + min(0.65, max(0.05, duration_ms / 1000.0)))
        self._native_suppress_timer.setInterval(30)
        if not self._native_suppress_timer.isActive():
            self._native_suppress_timer.start()

    def _suppress_native_soon(self, duration_ms=2000):
        self._start_suppression(duration_ms)

    # --------------------------------------------------------------- startup
    def ensure_spotify(self):
        if mpris_ready():
            QTimer.singleShot(400, self._hide_native_if_background)
            self.start_attempts = 0
            self.start_timer.stop()
            return

        self._set_texts("Starting Spotify…", "WAITING FOR MPRIS", "CONNECTING")

        if not spotify_running():
            subprocess.Popen(
                ["spotify"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True
            )
        self._start_suppression(1200)

        self.start_attempts = 0
        self.start_timer.start(500)

    def check_startup(self):
        self.start_attempts += 1

        # Keep the native window out of sight during startup.
        self._start_suppression(1200)

        if mpris_ready():
            self.start_timer.stop()
            self._set_texts("Starting Spotify…", "CONNECTED", "PLEASE WAIT")
            pending = self._pending_start_action
            self._pending_start_action = None
            if pending is not None:
                kind, arg = pending
                if kind == "open":
                    self._execute_open(arg)
                elif kind == "cmd":
                    run(["playerctl", "-p", "spotify", arg])
                    self._start_suppression(1200)
                    QTimer.singleShot(300, self.refresh)
            self._start_suppression(1800)
            self.refresh()
        elif self.start_attempts >= 60:
            self.start_timer.stop()
            self._pending_start_action = None
            self._set_texts("Spotify did not respond",
                            "MPRIS CONNECTION FAILED",
                            "Try opening Spotify once")

    def open_native(self):
        self._close_all_overlays()
        self._native_exposed = True
        self._focus_restore_until = 0.0
        self._suppress_until = 0.0
        self._suppress_fast_until = 0.0
        self._native_suppress_timer.stop()
        self._pending_start_action = None
        self.start_timer.stop()
        self.hide()
        show_spotify()

    def _set_live_timers(self, active):
        """Run polling/window timers only while the HUD is shown."""
        if not hasattr(self, "refresh_timer"):
            return
        if active:
            if not self.progress_timer.isActive():
                self.progress_timer.start(100)
            if not self.refresh_timer.isActive():
                self.refresh_timer.start(1000)
            if not self._native_guard_timer.isActive():
                self._native_guard_timer.start(350)
        else:
            self.progress_timer.stop()
            self.refresh_timer.stop()
            self._native_guard_timer.stop()
            self._native_suppress_timer.stop()
            self.start_timer.stop()

    def enter_hidden_mode(self):
        """Start as a background shortcut listener without showing the HUD."""
        self._set_live_timers(False)

    def show_hud(self):
        self._native_exposed = False
        self._set_live_timers(True)
        self.refresh()
        self.ensure_spotify()
        self._update_feature_widgets()
        self.show()
        self.raise_()
        self.activateWindow()
        self._install_app_filter()
        self._viz_timer.start()
        self._sync_cava_feed()
        self.apply_window_rules()
        self._focus_restore_until = time.monotonic() + 4.0
        self._suppress_native_soon()
        if self._web_bootstrap_pending:
            self._web_bootstrap_pending = False
            if self.auth.is_connected():
                QTimer.singleShot(150, self._bootstrap_web)

    def apply_window_rules(self):
        def apply():
            run([
                "wmctrl", "-r", TITLE,
                "-b", "add,above"
            ])
            # Show the HUD on every virtual desktop. KWin 5 drops the
            # _NET_WM_STATE_STICKY state ("Sticky state not supported"), so
            # the EWMH way is _NET_WM_DESKTOP = -1 (all desktops). Our own
            # winId() is used, so Spotify's native window can never be
            # caught by this.
            run([
                "xdotool", "set_desktop_for_window",
                str(int(self.winId())), "-1"
            ])
        QTimer.singleShot(300, apply)
        QTimer.singleShot(1000, apply)

    def toggle(self):
        if self.isVisible():
            self.hide()
        else:
            self.show_hud()

    def hideEvent(self, event):
        self._close_all_overlays()
        self._remove_app_filter()
        self._viz_timer.stop()
        self._set_live_timers(False)
        if self._cava_feed is not None:
            self._cava_feed.stop()
        self._cava_ok = False
        super().hideEvent(event)

    # --------------------------------------------------------------- refresh
    def refresh(self):
        result = run([
            "playerctl", "-p", "spotify",
            "metadata", "--format", FMT
        ])

        if result.returncode != 0:
            if not self.start_timer.isActive():
                self._set_texts("Spotify is not connected",
                                "PRESS HUD SHORTCUT TO START", "")
            self.playing = False
            self.play_btn.playing = False
            self.length_us = 0
            self.pos_us = 0
            self._current_text = "0:00"
            self._duration_text = "0:00"
            self.seek.set_value(0.0)
            self.visualizer.set_playing(False)
            self._sync_cava_feed()
            if self.source_label != "Playing from Spotify":
                self._set_source("Playing from Spotify", None, None, None)
            if self._media_sig is not None:
                self._media_sig = None
                self.track_id = None
                self._item_is_episode = False
                self._item_is_local = False
                self._reset_like_for_track(None)
                self._on_lyrics_state_for_track()
            if self.art_url:
                self.art_url = ""
                self.art.set_image(None)
                self._apply_fallback_theme()
            self._sync_action_widgets()
            self._refresh_quick_menu_if_open()
            self.update()
            return

        raw = result.stdout.rstrip("\n")
        parts = raw.split("|||")
        if len(parts) < 12:
            parts = parts + [""] * (12 - len(parts))
        (status, title, artist, album, art, position, length,
         shuffle, loop, volume, trackid, xesam) = parts[:12]

        self._set_texts(
            title.strip() or "Nothing playing",
            artist.strip() or "Unknown artist",
            album.strip(),
        )

        now = time.monotonic()
        try:
            pos = max(0, int(float(position)))
        except (TypeError, ValueError):
            pos = 0
        try:
            length_us = max(0, int(float(length)))
        except (TypeError, ValueError):
            length_us = 0
        if now >= self._seek_settle_until:
            self.pos_us = pos
            self._pos_stamp = now
        self.length_us = length_us
        self._duration_text = _format_time(length_us)

        old_playing = self.playing
        self.playing = (status.strip() == "Playing")
        self.play_btn.playing = self.playing
        self.play_btn.setToolTip("Pause" if self.playing else "Play")
        self.visualizer.set_playing(self.playing)
        if self.playing != old_playing:
            self._sync_cava_feed()

        # Shuffle: MPRIS exposes a single real boolean (Off / Normal Shuffle).
        sh = _parse_bool(shuffle)
        self.shuffle = sh
        self.shuffle_btn.active = sh
        self.shuffle_btn.smart = False   # Smart Shuffle is not exposed by Spotify
        self.shuffle_btn.setToolTip(self._shuffle_tooltip())

        # Repeat: None / Playlist / Track
        loop_raw = loop.strip()
        loop_low = loop_raw.lower()
        if loop_low == "playlist":
            loop_mode = "Playlist"
        elif loop_low == "track":
            loop_mode = "Track"
        else:
            loop_mode = "None"
        self.loop = loop_mode
        self.repeat_btn.active = loop_mode != "None"
        self.repeat_btn.secondary = (loop_mode == "Track")
        self.repeat_btn.setToolTip(self._loop_tooltip(loop_mode))

        # Volume
        try:
            vol = max(0.0, min(1.0, float(volume)))
        except (TypeError, ValueError):
            vol = self.volume
        if now >= self._vol_settle_until and not self.vol_slider.is_dragging:
            self.volume = vol
            self.vol_slider.set_value(vol)
        self.volume_btn.muted = self.volume <= 0.001

        # Track / episode / local-file change detection.  Only real music
        # tracks have a track id that can be saved to Liked Songs/playlists.
        xesam_s = xesam.strip()
        trackid_s = trackid.strip()
        is_episode = (
            "spotify:episode:" in xesam_s or "spotify:episode:" in trackid_s
            or "/episode/" in xesam_s or "/episode/" in trackid_s
        )
        is_local = ("spotify:local:" in xesam_s or "spotify:local:" in trackid_s)
        raw_tid = _track_id_from(trackid_s, xesam_s)
        tid = None if (is_episode or is_local) else raw_tid
        media_sig = ((title or "").strip(), (artist or "").strip(),
                     (album or "").strip(), trackid_s, xesam_s)
        if media_sig != self._media_sig:
            self._media_sig = media_sig
            self._item_is_episode = is_episode
            self._item_is_local = is_local
            self.track_id = tid
            self._reset_like_for_track(tid)
            if tid and self.auth.is_connected():
                self._refresh_like_for_track(tid)
            self._on_lyrics_state_for_track()
            self._refresh_playback_context(force=True)
            self._sync_action_widgets()
            self._refresh_quick_menu_if_open()
        else:
            # Retry confirmation of like state after a transient API failure.
            if (tid and self.auth.is_connected() and not self._like_known
                    and not self._like_busy
                    and now - self._like_last_attempt > 8.0):
                self._refresh_like_for_track(tid)

        # Artwork -> palette extraction / blurred glass cross-fade
        art = art.strip()
        if art and art != self.art_url:
            self.art_url = art
            self.art.set_image(None)
            self._fetch_art(art)
        elif not art and self.art_url:
            self.art_url = ""
            self.art.set_image(None)
            self._apply_fallback_theme()

        # Slow context sync (keeps the source label truthful without spam)
        if self.auth.is_connected():
            self._refresh_playback_context()

        self._sync_action_widgets()
        self.update()

    def _on_progress_tick(self):
        if self.lyrics_enabled and self._lyrics_state == "synced" and self._lyrics_lines:
            idx = self._active_lyric_index(self._current_lyrics_pos_sec())
            if idx != self._lyrics_active_idx:
                self._lyrics_active_idx = idx
                self.update()
        if self.length_us <= 0:
            return
        if self.seek.is_dragging or self._seek_preview_text is not None:
            return
        now = time.monotonic()
        pos = self.pos_us
        if self.playing:
            pos = self.pos_us + int((now - self._pos_stamp) * 1_000_000)
        pos = max(0, min(pos, self.length_us))
        frac = pos / float(self.length_us)
        self.seek.set_value(frac)
        text = _format_time(pos)
        if text != self._current_text:
            self._current_text = text
            self.update()


# ---------------------------------------------------------------------------
# Built-in X11 global shortcut (Win+Alt+M) via libX11 and ctypes
# ---------------------------------------------------------------------------
class _X11ErrorEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("resourceid", ctypes.c_ulong),
        ("serial", ctypes.c_ulong),
        ("error_code", ctypes.c_ubyte),
        ("request_code", ctypes.c_ubyte),
        ("minor_code", ctypes.c_ubyte),
    ]


class _X11KeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("keycode", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _X11Event(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xkey", _X11KeyEvent),
        ("pad", ctypes.c_long * 24),
    ]


_X11_ERROR_CODES = []
_X11_ERROR_HANDLER_TYPE = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(_X11ErrorEvent)
)


def _x11_error_handler(display, event):
    try:
        _X11_ERROR_CODES.append(
            (int(event.contents.error_code), int(event.contents.request_code))
        )
    except Exception:
        pass
    return 0


# Keep a permanent reference: Xlib stores the function pointer process-wide.
_X11_ERROR_HANDLER = _X11_ERROR_HANDLER_TYPE(_x11_error_handler)


class X11GlobalHotkey(QObject):
    """Register Win+Alt+M on the X11 root window.

    Qt has no global-hotkey API, so this uses the system libX11 through
    ctypes (no new Python package).  A private Xlib connection is read by a
    daemon thread; activation is emitted as a Qt signal on the main thread.
    Registration failures are non-fatal and logged so basic mode and manual
    desktop shortcuts still work.
    """

    activated = pyqtSignal()

    MOD_ALT = 1 << 3       # Mod1Mask
    MOD_WIN = 1 << 6       # Mod4Mask (Super / Meta / Win)
    LOCK_MASK = 1 << 1     # Caps Lock
    NUM_LOCK_MASK = 1 << 4 # Num Lock (usually Mod2Mask)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        self._error = ""

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        if not os.environ.get("DISPLAY"):
            self._warn("no X11 DISPLAY is set")
            return
        self._stop.clear()
        self._ready.clear()
        self._error = ""
        self._thread = threading.Thread(
            target=self._run, name="wubby-hotkey", daemon=True
        )
        self._thread.start()
        self._ready.wait(2.0)
        if self._error:
            self._warn(self._error)

    def stop(self):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        self._thread = None

    @staticmethod
    def _load_x11():
        candidates = ["libX11.so.6"]
        found = ctypes.util.find_library("X11")
        if found and found not in candidates:
            candidates.append(found)
        last_error = None
        for name in candidates:
            try:
                return ctypes.CDLL(name)
            except OSError as exc:
                last_error = exc
        raise OSError("libX11 could not be loaded (%s)" % last_error)

    @staticmethod
    def _configure(lib):
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XCloseDisplay.restype = ctypes.c_int
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XKeysymToKeycode.restype = ctypes.c_uint
        lib.XGrabKey.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong,
            ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ]
        lib.XGrabKey.restype = ctypes.c_int
        lib.XUngrabKey.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong,
        ]
        lib.XUngrabKey.restype = ctypes.c_int
        lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XSync.restype = ctypes.c_int
        lib.XPending.argtypes = [ctypes.c_void_p]
        lib.XPending.restype = ctypes.c_int
        lib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.XNextEvent.restype = ctypes.c_int
        lib.XConnectionNumber.argtypes = [ctypes.c_void_p]
        lib.XConnectionNumber.restype = ctypes.c_int
        lib.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        lib.XSetErrorHandler.restype = ctypes.c_void_p

    def _warn(self, reason):
        print(
            "Wubby: global shortcut %s is unavailable (%s). "
            "Bind 'wubby --toggle' manually in your desktop shortcut "
            "settings as a fallback." % (HOTKEY_LABEL, reason),
            file=sys.stderr,
            flush=True,
        )

    def _run(self):
        lib = None
        dpy = None
        root = 0
        keycode = 0
        grab_mods = []
        previous_handler = None
        try:
            lib = self._load_x11()
            self._configure(lib)
            previous_handler = lib.XSetErrorHandler(
                ctypes.cast(_X11_ERROR_HANDLER, ctypes.c_void_p)
            )
            dpy = lib.XOpenDisplay(None)
            if not dpy:
                self._error = "could not open the X11 display"
                return
            root = lib.XDefaultRootWindow(dpy)
            keycode = int(lib.XKeysymToKeycode(dpy, ord(HOTKEY_KEY)))
            if not keycode:
                self._error = "key %r has no X11 keycode" % HOTKEY_KEY
                return

            detectable = False
            xkb_repeat = getattr(lib, "XkbSetDetectableAutoRepeat", None)
            if xkb_repeat is not None:
                xkb_repeat.argtypes = [
                    ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)
                ]
                xkb_repeat.restype = ctypes.c_int
                supported = ctypes.c_int(0)
                xkb_repeat(dpy, 1, ctypes.byref(supported))
                detectable = bool(supported.value)

            base = self.MOD_ALT | self.MOD_WIN
            grab_mods = [
                base,
                base | self.LOCK_MASK,
                base | self.NUM_LOCK_MASK,
                base | self.LOCK_MASK | self.NUM_LOCK_MASK,
            ]
            _X11_ERROR_CODES.clear()
            for mods in grab_mods:
                lib.XGrabKey(dpy, keycode, mods, root, 0, 1, 1)
            lib.XSync(dpy, 0)
            errors = list(_X11_ERROR_CODES)
            if errors:
                for mods in grab_mods:
                    lib.XUngrabKey(dpy, keycode, mods, root)
                lib.XSync(dpy, 0)
                grab_mods = []
            lib.XSetErrorHandler(previous_handler)
            previous_handler = None
            if errors:
                self._error = "%s is already grabbed by another application" % (
                    HOTKEY_LABEL
                )
                return

            self._ready.set()
            fd = lib.XConnectionNumber(dpy)
            pressed = False
            last_emit = 0.0
            event = _X11Event()
            while not self._stop.is_set():
                try:
                    readable, _, _ = select.select([fd], [], [], 0.2)
                except (OSError, ValueError):
                    break
                if not readable:
                    continue
                while lib.XPending(dpy) > 0:
                    lib.XNextEvent(dpy, ctypes.byref(event))
                    if event.type == 2 and event.xkey.keycode == keycode:
                        # 2 = KeyPress
                        now = time.monotonic()
                        if not pressed:
                            pressed = True
                            if detectable or (now - last_emit >= 0.35):
                                last_emit = now
                                self.activated.emit()
                    elif event.type == 3 and event.xkey.keycode == keycode:
                        # 3 = KeyRelease
                        pressed = False
        except Exception as exc:
            self._error = str(exc)
        finally:
            if previous_handler is not None and lib is not None:
                try:
                    lib.XSetErrorHandler(previous_handler)
                except Exception:
                    pass
            if dpy and lib is not None:
                try:
                    for mods in grab_mods:
                        lib.XUngrabKey(dpy, keycode, mods, root)
                    lib.XSync(dpy, 0)
                    lib.XCloseDisplay(dpy)
                except Exception:
                    pass
            self._ready.set()


# ---------------------------------------------------------------------------
# Socket controller + entry point (extended with hidden helper + --start-helper)
# ---------------------------------------------------------------------------
class Controller:
    def __init__(self, app, start_hidden=False):
        self.hud = HUD(start_hidden=start_hidden)
        if start_hidden:
            self.hud.enter_hidden_mode()

        try:
            os.unlink(SOCKET)
        except FileNotFoundError:
            pass

        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(SOCKET)
        os.chmod(SOCKET, 0o600)

        from PyQt5.QtCore import QSocketNotifier
        self.notifier = QSocketNotifier(
            self.sock.fileno(), QSocketNotifier.Read
        )
        self.notifier.activated.connect(self.receive)

        self.hotkey = X11GlobalHotkey(app)
        self.hotkey.activated.connect(self.hud.toggle)
        self.hotkey.start()
        app.aboutToQuit.connect(self.hotkey.stop)

        if start_hidden:
            print(
                "Wubby: background helper started hidden; press %s to toggle "
                "the HUD." % HOTKEY_LABEL,
                file=sys.stderr,
                flush=True,
            )
        else:
            self.hud.show_hud()

    def receive(self):
        try:
            command = self.sock.recv(128).decode().strip()
        except OSError:
            return

        if command == "toggle":
            self.hud.toggle()
        elif command == "spotify":
            self.hud.open_native()
        elif command == "disconnect":
            self.hud.disconnect_account()


def send_command(command):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        s.sendto(command.encode(), SOCKET)
        s.close()
        return True
    except OSError:
        return False



def _spawn_daemon(extra_args=()):
    cache_dir = Path.home() / ".cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    log = open(cache_dir / "wubby.log", "a")
    try:
        subprocess.Popen(
            [sys.executable, __file__, "--daemon", *extra_args],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True
        )
    finally:
        log.close()


def main():
    args = sys.argv[1:]
    if args and args[0] in ("--toggle", "--spotify"):
        command = "toggle" if args[0] == "--toggle" else "spotify"

        if send_command(command):
            return

        if command == "spotify":
            show_spotify()
            return

        _spawn_daemon()
        return

    if args and args[0] == "--start-helper":
        if not os.environ.get("DISPLAY"):
            print(
                "Wubby: no X11 DISPLAY is set; background helper not started.",
                file=sys.stderr,
            )
            sys.exit(1)
        if send_command("noop"):
            print("Wubby background helper is already running.")
            return
        _spawn_daemon(("--hidden",))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if send_command("noop"):
                print(
                    "Started Wubby background helper in the background "
                    "(%s toggles the HUD)." % HOTKEY_LABEL
                )
                return
            time.sleep(0.1)
        print(
            "Wubby: background helper did not become ready. "
            "See %s for details." % (Path.home() / ".cache/wubby.log"),
            file=sys.stderr,
        )
        sys.exit(1)

    if args and args[0] == "--auth":
        sys.exit(cli_auth())

    if args and args[0] == "--disconnect":
        if send_command("disconnect"):
            print("Disconnected. Stored Spotify tokens were removed.")
        else:
            auth = SpotifyAuth(AUTH_FILE)
            auth.disconnect()
            print("Disconnected. Stored Spotify tokens were removed from %s."
                  % AUTH_FILE)
        return

    start_hidden = "--daemon" in args and "--hidden" in args
    app = QApplication(sys.argv)
    app.setApplicationName("Wubby")
    controller = Controller(app, start_hidden=start_hidden)
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
