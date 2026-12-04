"""Authorize a desktop OAuth client and create a private LitLens folder.

The resulting secrets are written to .env.drive (gitignored), never printed.
Use a Desktop app OAuth client JSON downloaded from Google Cloud Console.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-json", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(".env.drive"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists; choose a new --output path to avoid overwriting secrets")
    installed = json.loads(args.client_json.read_text(encoding="utf-8"))["installed"]
    state = secrets.token_urlsafe(32)
    result: dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = parse_qs(urlparse(self.path).query)
            if query.get("state", [""])[0] != state:
                self.send_error(400, "Invalid OAuth state")
                return
            result["code"] = query.get("code", [""])[0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"LitLens authorization received. You may close this window.")

        def log_message(self, *_args: object) -> None:
            pass  # Callback URLs contain authorization codes.

    server = HTTPServer(("127.0.0.1", 0), Callback)
    redirect = f"http://127.0.0.1:{server.server_port}/"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": installed["client_id"], "redirect_uri": redirect,
        "response_type": "code", "scope": "https://www.googleapis.com/auth/drive.file",
        "access_type": "offline", "prompt": "consent", "state": state,
    })
    webbrowser.open(url)
    server.timeout = 600
    try:
        server.handle_request()
    finally:
        server.server_close()
    if not result.get("code"):
        raise SystemExit("Authorization did not complete. Run the command again.")
    with httpx.Client(timeout=30) as client:
        token = client.post("https://oauth2.googleapis.com/token", data={
            "client_id": installed["client_id"], "client_secret": installed["client_secret"],
            "code": result["code"], "redirect_uri": redirect, "grant_type": "authorization_code",
        })
        if not token.is_success or not token.json().get("refresh_token"):
            raise SystemExit("No refresh token returned. Re-authorize with offline consent.")
        payload = token.json()
        folder = client.post("https://www.googleapis.com/drive/v3/files", params={"fields": "id"},
            headers={"Authorization": f"Bearer {payload['access_token']}"},
            json={"name": "LitLens", "mimeType": "application/vnd.google-apps.folder"})
        if not folder.is_success:
            raise SystemExit("Could not create the private LitLens folder.")
    values = {"STORAGE_BACKEND": "google_drive", "GOOGLE_DRIVE_FOLDER_ID": folder.json()["id"],
              "GOOGLE_DRIVE_CLIENT_ID": installed["client_id"],
              "GOOGLE_DRIVE_CLIENT_SECRET": installed["client_secret"],
              "GOOGLE_DRIVE_REFRESH_TOKEN": payload["refresh_token"]}
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write("\n".join(f"{key}={json.dumps(value)}" for key, value in values.items()) + "\n")
    print(f"Connected. Secrets saved to {args.output.name}; keep this file private and never commit it.")


if __name__ == "__main__":
    main()
