#!/usr/bin/env python3
"""Tiny Google Drive client for the review-publish-loop skill.

Replaces rclone: uses the user's own OAuth client + a loopback flow,
stores refresh_token locally, refreshes access tokens on demand, and
uploads docx files as native Google Docs via multipart/related.

All payloads are raw bytes — never base64.

Config file: ~/.config/claude-review-publish-loop/drive.json
  {
    "client_id": "...apps.googleusercontent.com",
    "client_secret": "...",
    "refresh_token": "...",         # written by `auth`
    "access_token": "...",          # cached, refreshed on demand
    "expiry": "2026-04-22T..."      # ISO-8601 UTC
  }

Subcommands:
  auth                                     One-time browser OAuth; writes refresh_token.
  upload <folder_id> <title> <docx_path>   Uploads docx as a native Google Doc. Prints JSON: {id,webViewLink}.
  export <doc_id> [mime]                   Exports a Google Doc back to text. Default mime: text/plain.
                                           Prints the exported body to stdout.
  find-folder <name>                       Lists root-level folders matching name. JSON list of {id,name}.
  mkdir <name>                             Creates a root-level folder. JSON {id,name}.
  whoami                                   Prints the authorized user's email.

Exit codes: 0 ok, 2 auth missing / invalid, 3 API error, 4 usage error.
"""
from __future__ import annotations

import datetime as _dt
import http.server
import json
import os
import socket
import ssl  # noqa: F401  (imported lazily by urllib)
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from pathlib import Path

CONFIG_PATH = Path.home() / ".config/claude-review-publish-loop/drive.json"
SCOPE = "https://www.googleapis.com/auth/drive"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
UPLOAD_API = "https://www.googleapis.com/upload/drive/v3/files"

# ---------------- config I/O ----------------


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        die(2, f"missing config at {CONFIG_PATH} — run: drive.py auth")
    with CONFIG_PATH.open() as f:
        return json.load(f)


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(CONFIG_PATH)


def die(code: int, msg: str) -> None:
    sys.stderr.write(f"drive.py: {msg}\n")
    sys.exit(code)


# ---------------- HTTP helpers ----------------


def _http(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    data: bytes | None = None,
    params: dict | None = None,
) -> dict | bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as resp:
            body = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            if ctype.startswith("application/json"):
                return json.loads(body.decode("utf-8"))
            return body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        die(3, f"HTTP {e.code} {method} {url}\n{body}")


# ---------------- OAuth ----------------


def _pick_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _CodeCatcher(http.server.BaseHTTPRequestHandler):
    server_code: str | None = None
    server_error: str | None = None

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if "code" in qs:
            type(self).server_code = qs["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<h2>Authorization received.</h2>"
                b"<p>You can close this tab and return to the terminal.</p>"
            )
        elif "error" in qs:
            type(self).server_error = qs["error"][0]
            self.send_response(400)
            self.end_headers()
            self.wfile.write(f"Error: {qs['error'][0]}".encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *_a, **_kw) -> None:  # silence
        pass


def cmd_auth() -> None:
    cfg = load_config() if CONFIG_PATH.exists() else {}
    if not cfg.get("client_id") or not cfg.get("client_secret"):
        die(2, "client_id and client_secret must already be in drive.json before running auth")

    port = _pick_port()
    redirect_uri = f"http://127.0.0.1:{port}"
    state = uuid.uuid4().hex
    auth_url = f"{AUTH_URL}?" + urllib.parse.urlencode(
        {
            "client_id": cfg["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )

    server = http.server.HTTPServer(("127.0.0.1", port), _CodeCatcher)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    sys.stderr.write(
        f"Opening browser for Google OAuth (redirect URI {redirect_uri}).\n"
        f"If it doesn't open, visit manually:\n{auth_url}\n"
    )
    webbrowser.open(auth_url)

    # Wait (up to 5 min) for the browser callback.
    import time

    deadline = time.time() + 300
    while time.time() < deadline and _CodeCatcher.server_code is None and _CodeCatcher.server_error is None:
        time.sleep(0.2)
    server.shutdown()

    if _CodeCatcher.server_error:
        die(3, f"oauth error: {_CodeCatcher.server_error}")
    if not _CodeCatcher.server_code:
        die(3, "timed out waiting for oauth callback")

    # Exchange code for tokens.
    data = urllib.parse.urlencode(
        {
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "code": _CodeCatcher.server_code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
    ).encode()
    resp = _http("POST", TOKEN_URL, headers={"Content-Type": "application/x-www-form-urlencoded"}, data=data)
    assert isinstance(resp, dict)

    cfg["refresh_token"] = resp["refresh_token"]
    cfg["access_token"] = resp["access_token"]
    cfg["expiry"] = (
        _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=int(resp["expires_in"]) - 60)
    ).isoformat()
    save_config(cfg)

    # Sanity check — print authorized user.
    email = _whoami(cfg["access_token"])
    print(json.dumps({"ok": True, "authorized_as": email}))


def _refresh(cfg: dict) -> str:
    if not cfg.get("refresh_token"):
        die(2, "no refresh_token — run: drive.py auth")
    # If the cached access_token has >=60s left, reuse it.
    exp = cfg.get("expiry")
    if exp and cfg.get("access_token"):
        try:
            remaining = (_dt.datetime.fromisoformat(exp) - _dt.datetime.now(_dt.timezone.utc)).total_seconds()
        except ValueError:
            remaining = -1
        if remaining > 60:
            return cfg["access_token"]
    data = urllib.parse.urlencode(
        {
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "refresh_token": cfg["refresh_token"],
            "grant_type": "refresh_token",
        }
    ).encode()
    resp = _http("POST", TOKEN_URL, headers={"Content-Type": "application/x-www-form-urlencoded"}, data=data)
    assert isinstance(resp, dict)
    cfg["access_token"] = resp["access_token"]
    cfg["expiry"] = (
        _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=int(resp["expires_in"]) - 60)
    ).isoformat()
    save_config(cfg)
    return cfg["access_token"]


def _whoami(access_token: str) -> str:
    resp = _http(
        "GET",
        f"{API}/about",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"fields": "user(emailAddress)"},
    )
    assert isinstance(resp, dict)
    return resp["user"]["emailAddress"]


# ---------------- commands ----------------


def cmd_whoami() -> None:
    cfg = load_config()
    print(_whoami(_refresh(cfg)))


def cmd_find_folder(name: str) -> None:
    cfg = load_config()
    token = _refresh(cfg)
    q = (
        f"mimeType = 'application/vnd.google-apps.folder' "
        f"and name = {_q(name)} and trashed = false and 'root' in parents"
    )
    resp = _http(
        "GET",
        f"{API}/files",
        headers={"Authorization": f"Bearer {token}"},
        params={"q": q, "fields": "files(id,name,modifiedTime)"},
    )
    assert isinstance(resp, dict)
    print(json.dumps(resp["files"], indent=2))


def cmd_mkdir(name: str) -> None:
    cfg = load_config()
    token = _refresh(cfg)
    body = json.dumps({"name": name, "mimeType": "application/vnd.google-apps.folder"}).encode()
    resp = _http(
        "POST",
        f"{API}/files",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        data=body,
        params={"fields": "id,name"},
    )
    assert isinstance(resp, dict)
    print(json.dumps(resp, indent=2))


def cmd_export(doc_id: str, mime: str = "text/plain") -> None:
    cfg = load_config()
    token = _refresh(cfg)
    body = _http(
        "GET",
        f"{API}/files/{doc_id}/export",
        headers={"Authorization": f"Bearer {token}"},
        params={"mimeType": mime},
    )
    # _http returns bytes for non-JSON responses, dict for JSON.
    if isinstance(body, bytes):
        sys.stdout.buffer.write(body)
    else:
        print(json.dumps(body, indent=2))


def cmd_upload(folder_id: str, title: str, path: str) -> None:
    cfg = load_config()
    token = _refresh(cfg)
    with open(path, "rb") as f:
        body_bytes = f.read()

    metadata = {
        "name": title,
        "parents": [folder_id],
        "mimeType": "application/vnd.google-apps.document",
    }

    boundary = f"----claude-{uuid.uuid4().hex}"
    b = boundary.encode()
    parts = [
        b"--" + b + b"\r\n",
        b"Content-Type: application/json; charset=UTF-8\r\n\r\n",
        json.dumps(metadata).encode("utf-8") + b"\r\n",
        b"--" + b + b"\r\n",
        b"Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n",
        body_bytes + b"\r\n",
        b"--" + b + b"--\r\n",
    ]
    payload = b"".join(parts)

    resp = _http(
        "POST",
        UPLOAD_API,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
            "Content-Length": str(len(payload)),
        },
        data=payload,
        params={
            "uploadType": "multipart",
            "supportsAllDrives": "true",
            "fields": "id,name,mimeType,webViewLink,parents",
        },
    )
    assert isinstance(resp, dict)
    print(json.dumps(resp, indent=2))


# ---------------- utils ----------------


def _q(s: str) -> str:
    """Escape a string for a Drive query — single-quoted, backslash-escape single quotes and backslashes."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


# ---------------- main ----------------


def main(argv: list[str]) -> None:
    if len(argv) < 2:
        die(4, __doc__ or "usage")
    cmd, args = argv[1], argv[2:]
    if cmd == "auth":
        cmd_auth()
    elif cmd == "whoami":
        cmd_whoami()
    elif cmd == "find-folder":
        if len(args) != 1:
            die(4, "usage: drive.py find-folder <name>")
        cmd_find_folder(args[0])
    elif cmd == "mkdir":
        if len(args) != 1:
            die(4, "usage: drive.py mkdir <name>")
        cmd_mkdir(args[0])
    elif cmd == "upload":
        if len(args) != 3:
            die(4, "usage: drive.py upload <folder_id> <title> <docx_path>")
        cmd_upload(*args)
    elif cmd == "export":
        if len(args) not in (1, 2):
            die(4, "usage: drive.py export <doc_id> [mime]")
        cmd_export(*args)
    else:
        die(4, f"unknown command: {cmd}")


if __name__ == "__main__":
    main(sys.argv)
