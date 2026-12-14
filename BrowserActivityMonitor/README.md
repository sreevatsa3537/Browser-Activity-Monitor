# Browser Activity & Keyboard Test Monitor

A user-controlled Chromium extension and Windows desktop receiver, with an optional authenticated remote dashboard through Cloudflare Tunnel.

## Features

- Visible Tkinter desktop dashboard and local HTTP receiver at `127.0.0.1:8765`.
- SQLite storage for hostname-only site visits and marked test-field key-name events.
- Separate user opt-ins for site logging and keyboard test diagnostics.
- Optional internet-accessible dashboard/API (`remote_server.py`) on `127.0.0.1:8766`.
- Cloudflare Tunnel deployment guide with separate dashboard and device-ingest hostnames.
- Dashboard login, per-device tokens, device list, last-seen status, pause/resume/revoke controls, and recent activity.
- CSV/TXT local export and database clearing.
- No full URLs, page contents, form values, passwords, or general keyboard input are collected.

## Requirements

- Windows 10/11
- Python 3.10+
- Chrome, Edge, or Brave (Chromium Manifest V3)
- No Python runtime dependencies

## Local-only use

```powershell
python -m unittest discover -s tests -v
python app.py
```

Click **Start receiver** in the desktop app. Load the `extension` folder unpacked in `chrome://extensions`, `edge://extensions`, or `brave://extensions`. Enable site logging explicitly in the extension popup. Keyboard diagnostics are separate and only operate on explicitly marked test fields.

## Internet-accessible remote dashboard

See **[CLOUDFLARE_SETUP.md](CLOUDFLARE_SETUP.md)** for the full setup. In brief:

1. Create two Cloudflare Tunnel published hostnames (`monitor.yourdomain` and `ingest.yourdomain`) both routed to `http://localhost:8766`.
2. Protect only the dashboard hostname with Cloudflare Access.
3. Run `.\run_remote_server.ps1` from PowerShell.
4. Sign in at the dashboard, enroll each device, and copy its one-time device token.
5. Configure the extension with the ingest URL and device token; then explicitly enable site logging / test-field diagnostics.

The dashboard also requires its own username/password. This remote password does not protect local Tkinter settings. The ingest hostname is not protected by interactive Access; each enrolled device must present its own bearer token. Do not expose port 8766 directly to the Internet.

## Data handling

- Site visits: lowercase hostname + timestamp only.
- Keyboard test: key name + field tag/type + hostname + timestamp, only for `data-km-test="true"` or an id/name beginning with `km-test`.
- Password and hidden fields are rejected. Typed field values are never captured.
- Remote tokens are stored hashed in the remote SQLite database and shown once at enrollment.
- Remote events are not queued offline; failed uploads are dropped.
- Pause blocks uploads for a device; disable the relevant extension controls locally to stop collection on that device. Revoke permanently invalidates its token.

## Database locations

- Local: `%USERPROFILE%\\BrowserKeyboardMonitor\\activity.sqlite3`
- Remote: `%USERPROFILE%\\BrowserKeyboardMonitor\\remote_activity.sqlite3`

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Build local desktop EXE

```powershell
py -m pip install --upgrade pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --windowed --name BrowserActivityMonitor app.py
```

The extension and remote dashboard server remain separate project components. This EXE command builds only the local Tkinter app; it does not package or deploy the remote server or extension.

## Limitations

- Chromium browsers only; Firefox needs an API/manifest adaptation.
- Browser internal pages and non-HTTP(S) URLs are not logged.
- Cloudflare account/domain/tunnel/Access setup is performed by the owner; the source package does not deploy into a Cloudflare account automatically.
