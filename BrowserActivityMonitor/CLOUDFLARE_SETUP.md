# Cloudflare Tunnel deployment

This publishes the dashboard and device-ingest API without opening an inbound port on the Windows PC. Keep `remote_server.py` bound to `127.0.0.1`; do not port-forward 8766 from your router.

## Prerequisites

- Cloudflare account and a domain whose DNS is managed by Cloudflare.
- Windows PC running this project, with `cloudflared` installed.

## 1. Choose two hostnames

Replace `example.com` with your domain:

- Dashboard: `monitor.example.com`
- Device ingestion: `ingest.example.com`

They must be different. The dashboard hostname uses Cloudflare Access. The ingest hostname uses per-device bearer tokens and must not be placed behind an interactive Access login, because extension service workers cannot complete interactive sign-in.

## 2. Create a Cloudflare Tunnel

1. Cloudflare Dashboard → **Networking → Tunnels** → Create tunnel.
2. Select Windows and follow the displayed `cloudflared` installation/run instructions.
3. Add two **Published application** routes, both targeting `http://localhost:8766`:
   - `monitor.example.com` → `http://localhost:8766`
   - `ingest.example.com` → `http://localhost:8766`
4. Do not expose port 8766 directly to the Internet.

Official guide: [Set up Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/get-started/).

## 3. Protect the dashboard with Cloudflare Access

1. Cloudflare Dashboard → **Zero Trust → Access controls → Applications**.
2. Create a **Self-hosted** application for `monitor.example.com`.
3. Add an Allow policy for your email address (or identity-provider group).
4. Enable email one-time PIN or another supported identity provider.
5. Do not apply interactive Access to `ingest.example.com`; the application authenticates ingestion with a unique token per device.

Official guide: [Publish a self-hosted application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/). Access denies by default, so create an explicit Allow policy for your account.

The dashboard also has its own username/password login as a second application-level gate. This is separate from the password-free local Tkinter settings.

## 4. Start the remote API on Windows

Open PowerShell in the project directory:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\run_remote_server.ps1
```

Enter both hostnames and a unique dashboard username/password (minimum 14 characters). The script prompts for the password securely and passes it to the server process through environment variables; it is not written into project files. Keep this PowerShell process running while using the remote dashboard.

Open `https://monitor.example.com` and sign in. The service listens only on `127.0.0.1:8766`.

## 5. Enroll each browser/device

1. Sign in and use **Enroll a device**.
2. Give it a recognizable name and generate a token.
3. Copy the token immediately. The server stores only its SHA-256 hash and cannot display it again.
4. On that device, load this project's `extension` folder unpacked in Chrome, Edge, or Brave.
5. Open the extension popup. Under **Remote dashboard connection**, enter `https://ingest.example.com/ingest` and paste the device token.
6. Click **Connect this device** and approve the browser's host permission for that exact ingest origin.
7. Enable site logging explicitly. Keyboard test diagnostics remain a separate per-tab opt-in.

The extension does not queue events offline. If the network/API is unavailable, events are dropped instead of being uploaded later.

## 6. Dashboard controls

- **Pause** disables uploads for that device at the server.
- **Resume** re-enables uploads.
- **Revoke** permanently invalidates the token. Enroll a new token to reconnect.
- **Sign out** ends the dashboard session.
- On the device, disable site logging and keyboard test diagnostics in the extension to stop collection locally.

## Data and security model

- Site visits: hostname + timestamp only; no URL path, query string, page text, or form data.
- Keyboard diagnostics: key names only, from explicitly marked test fields; password/hidden fields are excluded.
- Per-device bearer tokens are shown once and stored as SHA-256 hashes.
- Dashboard sessions use HTTP-only, SameSite=Strict cookies, CSRF tokens, and a 12-hour expiry. Restarting the API invalidates sessions.
- The service validates the dashboard and ingest Host names.
- Use HTTPS through Cloudflare. Do not share device tokens or commit them to source control.
- Anyone with local access to the remote SQLite database can inspect stored event records; secure the Windows account and backups.

## Local development without Cloudflare

For local API testing, set `REMOTE_ADMIN_PASSWORD` to a unique password of at least 14 characters and run `python remote_server.py` with no hostname variables. Use `http://127.0.0.1:8766` as the dashboard and `http://127.0.0.1:8766/ingest` as the ingest URL. The extension permits HTTP only for localhost. The original local receiver at `127.0.0.1:8765` remains available when remote settings are not configured.
