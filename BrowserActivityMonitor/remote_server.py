"""Authenticated remote dashboard and token-authenticated device ingest API.

Run behind Cloudflare Tunnel. Dashboard authentication is local to this app;
Cloudflare Access can be added as a second gate on the dashboard hostname.
Device ingestion uses per-device bearer tokens and must use a separate hostname
that is NOT protected by interactive Cloudflare Access.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import secrets
import sqlite3
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from monitor_core import validate_event

HOST = "127.0.0.1"
PORT = 8766
DB_PATH = Path.home() / "BrowserKeyboardMonitor" / "remote_activity.sqlite3"
MAX_BODY = 8192
SESSION_TTL = 12 * 60 * 60


class RemoteStore:
    def __init__(self, path: Path | str = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    token_hash TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    last_seen INTEGER,
                    revoked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL REFERENCES devices(id),
                    event_type TEXT NOT NULL CHECK(event_type IN ('site_visit','keyboard_test')),
                    domain TEXT NOT NULL,
                    event_timestamp INTEGER NOT NULL,
                    key_name TEXT,
                    field_tag TEXT,
                    field_type TEXT,
                    received_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_remote_events_time
                    ON events(event_timestamp DESC);
                CREATE INDEX IF NOT EXISTS idx_remote_events_device
                    ON events(device_id, event_timestamp DESC);
            """)

    def _connect(self):
        con = sqlite3.connect(str(self.path), timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create_device(self, name: str):
        name = " ".join(name.strip().split())
        if not name or len(name) > 80:
            raise ValueError("Device name must be 1–80 characters")
        device_id = secrets.token_hex(12)
        token = secrets.token_urlsafe(36)
        with self._lock, self._connect() as con:
            con.execute("""INSERT INTO devices(id,name,token_hash,created_at)
                          VALUES(?,?,?,?)""",
                        (device_id, name, self._hash_token(token), int(time.time())))
        # The cleartext token is returned once and is never stored.
        return {"id": device_id, "name": name, "token": token}

    def authenticate_device(self, token: str):
        if not isinstance(token, str) or not (32 <= len(token) <= 200):
            return None
        token_hash = self._hash_token(token)
        with self._lock, self._connect() as con:
            row = con.execute("""SELECT id, enabled, revoked FROM devices
                                  WHERE token_hash=?""", (token_hash,)).fetchone()
            if not row or not row["enabled"] or row["revoked"]:
                return None
            return row["id"]

    def ingest(self, device_id: str, event: dict):
        with self._lock, self._connect() as con:
            row = con.execute("SELECT enabled,revoked FROM devices WHERE id=?",
                              (device_id,)).fetchone()
            if not row or not row["enabled"] or row["revoked"]:
                raise PermissionError("Device is paused or revoked")
            con.execute("""INSERT INTO events(
                device_id,event_type,domain,event_timestamp,key_name,
                field_tag,field_type,received_at
            ) VALUES(?,?,?,?,?,?,?,?)""", (
                device_id, event["event_type"], event["domain"], event["timestamp"],
                event.get("key"), event.get("tag"), event.get("field_type"), int(time.time())
            ))
            con.execute("UPDATE devices SET last_seen=? WHERE id=?",
                        (int(time.time()), device_id))

    def devices(self):
        with self._connect() as con:
            rows = con.execute("""SELECT d.id,d.name,d.enabled,d.revoked,
                d.created_at,d.last_seen,COUNT(e.id) AS event_count
                FROM devices d LEFT JOIN events e ON e.device_id=d.id
                GROUP BY d.id ORDER BY d.created_at DESC""").fetchall()
            return [dict(r) for r in rows]

    def set_device(self, device_id: str, *, enabled=None, revoked=None):
        fields, values = [], []
        if enabled is not None:
            fields.append("enabled=?"); values.append(int(bool(enabled)))
        if revoked is not None:
            fields.append("revoked=?"); values.append(int(bool(revoked)))
        if not fields:
            return False
        values.append(device_id)
        with self._connect() as con:
            cur = con.execute(f"UPDATE devices SET {','.join(fields)} WHERE id=?", values)
            return cur.rowcount == 1

    def recent_events(self, limit=200):
        limit = max(1, min(int(limit), 1000))
        with self._connect() as con:
            rows = con.execute("""SELECT e.id,e.device_id,d.name AS device_name,
                e.event_type,e.domain,e.event_timestamp,e.key_name,e.field_tag,
                e.field_type,e.received_at FROM events e
                JOIN devices d ON d.id=e.device_id
                ORDER BY e.event_timestamp DESC,e.id DESC LIMIT ?""", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def summary(self):
        with self._connect() as con:
            return {
                "events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "devices": con.execute("SELECT COUNT(*) FROM devices WHERE revoked=0").fetchone()[0],
                "active_devices": con.execute(
                    "SELECT COUNT(*) FROM devices WHERE enabled=1 AND revoked=0"
                ).fetchone()[0],
            }


LOGIN_HTML = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Browser Activity Monitor · Sign in</title><style>
body{font:15px Segoe UI,Arial;background:#f4f6fa;margin:0;display:grid;min-height:100vh;place-items:center;color:#182230}.card{background:white;padding:30px;border:1px solid #dce2ea;border-radius:14px;width:min(360px,calc(100% - 60px));box-shadow:0 12px 35px #15253b12}input,button{box-sizing:border-box;width:100%;padding:11px;margin:7px 0;border:1px solid #cbd5e1;border-radius:8px;font:inherit}button{background:#185adb;color:white;border:0;font-weight:600;cursor:pointer}.muted{color:#596579;font-size:13px;line-height:1.5}.error{color:#b42318}
</style></head><body><form class=card method=post action=/login><h2>Browser Activity Monitor</h2><p class=muted>Sign in to view activity from your enrolled devices.</p>{error}<label>Username<input name=username autocomplete=username required maxlength=80></label><label>Password<input name=password type=password autocomplete=current-password required></label><button type=submit>Sign in</button><p class=muted>Monitoring is opt-in on each enrolled device. Device users can pause or disconnect locally.</p></form></body></html>"""


def dashboard_html(csrf: str):
    return r'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Browser Activity Monitor</title><style>
:root{font:14px Segoe UI,Arial;color:#172033;background:#f5f7fb}body{margin:0}.wrap{max-width:1180px;margin:auto;padding:24px}.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}.muted{color:#647084}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:20px 0}.card{background:white;border:1px solid #e0e5ed;border-radius:12px;padding:16px}.metric{font-size:27px;font-weight:700;margin-top:6px}button,input{font:inherit;padding:9px 11px;border:1px solid #ccd4df;border-radius:8px}button{cursor:pointer;background:white}button.primary{background:#175cd3;color:white;border-color:#175cd3}button.danger{color:#b42318}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}input{min-width:220px}table{width:100%;border-collapse:collapse;background:white}th,td{text-align:left;padding:10px;border-bottom:1px solid #e8edf3;vertical-align:top}th{color:#596579;font-weight:600;background:#fafbfc}.tablewrap{overflow:auto;border:1px solid #e0e5ed;border-radius:10px;margin-top:10px}.pill{display:inline-block;padding:3px 8px;border-radius:99px;background:#e8f1ff;color:#175cd3;font-size:12px}.off{background:#fff0ed;color:#b42318}.section{margin-top:22px}.token{word-break:break-all;background:#f0f4f8;padding:10px;border-radius:8px;margin-top:8px}.notice{padding:10px;background:#fff7e6;border:1px solid #ffe2a8;border-radius:8px;margin-top:10px}.hidden{display:none}@media(max-width:700px){.grid{grid-template-columns:1fr}}
</style></head><body><main class="wrap"><header class="top"><div><h1>Browser Activity Monitor</h1><div class="muted">Remote device dashboard · domain visits and marked test-field key names only</div></div><button id="logout">Sign out</button></header>
<div class="grid"><div class="card"><div class="muted">Total events</div><div class="metric" id="eventCount">—</div></div><div class="card"><div class="muted">Enrolled devices</div><div class="metric" id="deviceCount">—</div></div><div class="card"><div class="muted">Active devices</div><div class="metric" id="activeCount">—</div></div></div>
<section class="card"><h2>Enroll a device</h2><p class="muted">Create a device token, then enter the ingest URL and token in that device's browser extension. The token is shown only once.</p><div class="row"><input id="deviceName" maxlength="80" placeholder="Device name (e.g. Work laptop)"><button class="primary" id="createDevice">Generate enrollment token</button></div><div id="newToken" class="hidden"><div class="notice">Copy this token now. It cannot be retrieved later.</div><div class="token" id="tokenValue"></div><button id="copyToken">Copy token</button></div></section>
<section class="section"><h2>Enrolled devices</h2><div class="tablewrap"><table><thead><tr><th>Device</th><th>Status</th><th>Last seen</th><th>Events</th><th>Controls</th></tr></thead><tbody id="devices"></tbody></table></div></section>
<section class="section"><h2>Recent activity</h2><p class="muted">No page contents, URLs, form values, passwords, or general keystrokes are collected.</p><div class="tablewrap"><table><thead><tr><th>Time</th><th>Device</th><th>Type</th><th>Domain</th><th>Key / field</th></tr></thead><tbody id="events"></tbody></table></div></section>
</main><script>
const CSRF=''' + json.dumps(csrf) + r''';
async function api(path,opts={}){const r=await fetch(path,{...opts,headers:{'Content-Type':'application/json','X-CSRF-Token':CSRF,...(opts.headers||{})}});if(r.status===401){location.href='/login';throw Error('Session expired')}const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.error||('HTTP '+r.status));return d}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function when(ts){return ts?new Date(ts*1000).toLocaleString():'Never'}
async function refresh(){const [s,ds,es]=await Promise.all([api('/api/summary'),api('/api/devices'),api('/api/events')]);eventCount.textContent=s.events;deviceCount.textContent=s.devices;activeCount.textContent=s.active_devices;devices.innerHTML=ds.devices.map(d=>`<tr><td><b>${esc(d.name)}</b><div class="muted">${esc(d.id)}</div></td><td><span class="pill ${d.enabled&&!d.revoked?'':'off'}">${d.revoked?'Revoked':d.enabled?'Enabled':'Paused'}</span></td><td>${when(d.last_seen)}</td><td>${d.event_count}</td><td><div class="row">${d.revoked?'':`<button data-action="toggle" data-id="${esc(d.id)}" data-enabled="${d.enabled?0:1}">${d.enabled?'Pause':'Resume'}</button><button class="danger" data-action="revoke" data-id="${esc(d.id)}">Revoke</button>`}</div></td></tr>`).join('')||'<tr><td colspan="5">No devices enrolled yet.</td></tr>';events.innerHTML=es.events.map(e=>`<tr><td>${when(Math.floor(e.event_timestamp/1000))}</td><td>${esc(e.device_name)}</td><td>${e.event_type==='site_visit'?'Site visit':'Keyboard test'}</td><td>${esc(e.domain)}</td><td>${e.event_type==='keyboard_test'?esc(e.key_name)+' · '+esc(e.field_tag)+'/'+esc(e.field_type):'—'}</td></tr>`).join('')||'<tr><td colspan="5">No events received yet.</td></tr>'}
document.getElementById('createDevice').onclick=async()=>{try{const d=await api('/api/devices',{method:'POST',body:JSON.stringify({name:deviceName.value})});tokenValue.textContent=d.token;newToken.classList.remove('hidden');deviceName.value='';await refresh()}catch(e){alert(e.message)}};
document.getElementById('copyToken').onclick=()=>navigator.clipboard.writeText(tokenValue.textContent);
document.getElementById('devices').onclick=async e=>{const b=e.target.closest('button[data-action]');if(!b)return;try{if(b.dataset.action==='revoke'&&!confirm('Revoke this device token permanently?'))return;await api('/api/devices/'+b.dataset.id,{method:'POST',body:JSON.stringify(b.dataset.action==='revoke'?{revoked:true}:{enabled:b.dataset.enabled==='1'})});await refresh()}catch(err){alert(err.message)}};
document.getElementById('logout').onclick=async()=>{await api('/api/logout',{method:'POST',body:'{}'});location.href='/login'};
refresh().catch(e=>alert(e.message));setInterval(()=>refresh().catch(()=>{}),15000);
</script></body></html>'''


class RemoteHandler(BaseHTTPRequestHandler):
    server: "RemoteHTTPServer"

    def log_message(self, *_):
        # Avoid writing domains, tokens, cookies, or event payloads to access logs.
        pass

    def _host_ok(self, kind):
        host = (self.headers.get("Host", "").split(":", 1)[0]).lower()
        expected = self.server.dashboard_host if kind == "dashboard" else self.server.ingest_host
        if expected:
            return host == expected
        return host in {"127.0.0.1", "localhost"}

    def _send(self, status, body=b"", content_type="application/json; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body: self.wfile.write(body)

    def _json(self, status, data, headers=None):
        self._send(status, json.dumps(data).encode(), headers=headers)

    def _body(self):
        n = int(self.headers.get("Content-Length", "0"))
        if n <= 0 or n > MAX_BODY: raise ValueError("Invalid request size")
        return self.rfile.read(n)

    def _json_body(self):
        data = json.loads(self._body().decode("utf-8"))
        if not isinstance(data, dict): raise ValueError("JSON object required")
        return data

    def _session(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        morsel = cookie.get("bam_session")
        sid = morsel.value if morsel else None
        session = self.server.sessions.get(sid) if sid else None
        if session and session["expires"] > time.time(): return sid, session
        if sid: self.server.sessions.pop(sid, None)
        return None, None

    def _require_session(self):
        sid, session = self._session()
        if not session:
            self._json(401, {"error": "Authentication required"})
            return None
        if self.command not in ("GET", "HEAD"):
            supplied = self.headers.get("X-CSRF-Token", "")
            if not secrets.compare_digest(supplied, session["csrf"]):
                self._json(403, {"error": "CSRF validation failed"})
                return None
        return session

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            self._json(200, {"ok": True, "service": "browser-activity-monitor"})
            return
        if not self._host_ok("dashboard"):
            self._json(421, {"error": "Wrong dashboard hostname"}); return
        if path == "/login":
            _, session = self._session()
            if session:
                self.send_response(303); self.send_header("Location", "/"); self.end_headers(); return
            self._send(200, LOGIN_HTML.replace("{error}", "").encode(), "text/html; charset=utf-8"); return
        if path == "/":
            _, session = self._session()
            if not session:
                self.send_response(303); self.send_header("Location", "/login"); self.end_headers(); return
            self._send(200, dashboard_html(session["csrf"]).encode(), "text/html; charset=utf-8"); return
        if path.startswith("/api/"):
            if not self._require_session(): return
            if path == "/api/summary": self._json(200, self.server.store.summary()); return
            if path == "/api/devices": self._json(200, {"devices": self.server.store.devices()}); return
            if path == "/api/events": self._json(200, {"events": self.server.store.recent_events()}); return
        self._json(404, {"error": "Not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/login":
            if not self._host_ok("dashboard"):
                self._json(421, {"error": "Wrong dashboard hostname"}); return
            try:
                body = parse_qs(self._body().decode("utf-8"))
                username = body.get("username", [""])[0]
                password = body.get("password", [""])[0]
            except Exception:
                self._send(400, b"Bad request", "text/plain"); return
            client_ip = self.headers.get("CF-Connecting-IP", self.client_address[0])
            failures = self.server.login_failures.get(client_ip, [])
            failures = [stamp for stamp in failures if stamp > time.time() - 900]
            if len(failures) >= 5:
                self.server.login_failures[client_ip] = failures
                self._send(429, b"Too many sign-in attempts. Try again in 15 minutes.", "text/plain; charset=utf-8")
                return
            if not (secrets.compare_digest(username, self.server.admin_user) and
                    secrets.compare_digest(password, self.server.admin_password)):
                failures.append(time.time())
                self.server.login_failures[client_ip] = failures
                page = LOGIN_HTML.replace("{error}", '<p class="error">Invalid username or password.</p>')
                self._send(401, page.encode(), "text/html; charset=utf-8"); return
            self.server.login_failures.pop(client_ip, None)
            sid, csrf = secrets.token_urlsafe(36), secrets.token_urlsafe(32)
            self.server.sessions[sid] = {"csrf": csrf, "expires": time.time() + SESSION_TTL}
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            self.send_response(303); self.send_header("Location", "/")
            self.send_header("Set-Cookie", f"bam_session={sid}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}{secure}")
            self.send_header("Cache-Control", "no-store"); self.end_headers(); return

        if path == "/ingest":
            if not self._host_ok("ingest"):
                self._json(421, {"error": "Wrong ingest hostname"}); return
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                self._json(401, {"error": "Device token required"}); return
            device_id = self.server.store.authenticate_device(auth[7:])
            if not device_id:
                self._json(403, {"error": "Invalid, paused, or revoked device token"}); return
            try:
                event = validate_event(self._json_body())
                self.server.store.ingest(device_id, event)
            except PermissionError as exc:
                self._json(403, {"error": str(exc)}); return
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)}); return
            self._json(202, {"ok": True}); return

        if not self._host_ok("dashboard"):
            self._json(421, {"error": "Wrong dashboard hostname"}); return
        if not self._require_session(): return
        try:
            data = self._json_body()
            if path == "/api/devices":
                created = self.server.store.create_device(str(data.get("name", "")))
                self._json(201, created); return
            if path.startswith("/api/devices/"):
                device_id = path.rsplit("/", 1)[-1]
                changed = self.server.store.set_device(
                    device_id, enabled=data.get("enabled"), revoked=data.get("revoked")
                )
                if not changed: self._json(404, {"error": "Device not found"})
                else: self._json(200, {"ok": True})
                return
            if path == "/api/logout":
                sid, _ = self._session()
                if sid: self.server.sessions.pop(sid, None)
                self._send(200, b'{"ok":true}', headers={
                    "Set-Cookie": "bam_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
                }); return
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._json(400, {"error": str(exc)}); return
        self._json(404, {"error": "Not found"})


class RemoteHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, store, admin_user, admin_password,
                 dashboard_host="", ingest_host=""):
        super().__init__(address, RemoteHandler)
        self.store = store
        self.admin_user = admin_user
        self.admin_password = admin_password
        self.dashboard_host = dashboard_host.lower().strip()
        self.ingest_host = ingest_host.lower().strip()
        self.sessions = {}
        self.login_failures = {}


def main():
    admin_user = os.environ.get("REMOTE_ADMIN_USER", "admin")
    admin_password = os.environ.get("REMOTE_ADMIN_PASSWORD", "")
    if len(admin_password) < 14:
        raise SystemExit("Set REMOTE_ADMIN_PASSWORD to a unique password of at least 14 characters.")
    dashboard_host = os.environ.get("REMOTE_DASHBOARD_HOST", "")
    ingest_host = os.environ.get("REMOTE_INGEST_HOST", "")
    if bool(dashboard_host) != bool(ingest_host):
        raise SystemExit("Set both REMOTE_DASHBOARD_HOST and REMOTE_INGEST_HOST, or neither for localhost development.")
    server = RemoteHTTPServer((HOST, PORT), RemoteStore(), admin_user,
                              admin_password, dashboard_host, ingest_host)
    print(f"Remote dashboard API listening on http://{HOST}:{PORT}")
    print(f"Dashboard hostname: {dashboard_host or 'localhost (development)'}")
    print(f"Ingest hostname: {ingest_host or 'localhost (development)'}")
    print("Press Ctrl+C to stop. Do not expose this port directly to the Internet.")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == "__main__":
    main()
