import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import csv

from monitor_core import validate_event, HOST, PORT
from database import EventDatabase

APP_TITLE = "Browser Activity & Keyboard Test Monitor"


class EventHandler(BaseHTTPRequestHandler):
    def _cors_headers(self):
        origin = self.headers.get("Origin", "")
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        if not (origin.startswith("chrome-extension://") or
                origin.startswith("moz-extension://")):
            self.send_error(403)
            return
        self.send_response(204)
        self._cors_headers()
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        if self.path != "/event":
            self.send_error(404)
            return

        origin = self.headers.get("Origin", "")
        if not (origin.startswith("chrome-extension://") or
                origin.startswith("moz-extension://")):
            self.send_error(403, "Browser extension origin required")
            return

        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 4096:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            event = validate_event(payload)
            self.server.event_queue.put(event)

            self.send_response(204)
            self._cors_headers()
            self.end_headers()
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.send_error(400, str(exc))

    def log_message(self, *_):
        pass


class MonitorApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("980x650")
        self.root.minsize(760, 480)

        self.event_queue = queue.Queue()
        self.db = EventDatabase()
        self.server = None
        self.server_thread = None
        self.running = False

        header = tk.Frame(root, padx=14, pady=12)
        header.pack(fill="x")
        tk.Label(
            header, text=APP_TITLE,
            font=("Segoe UI", 17, "bold")
        ).pack(anchor="w")
        tk.Label(
            header,
            text=("Site logging stores hostname + timestamp only. "
                  "Keyboard events are limited to explicitly marked test fields; "
                  "typed field contents are never stored."),
            wraplength=930, justify="left", fg="#444"
        ).pack(anchor="w", pady=(5, 0))

        bar = tk.Frame(root, padx=14, pady=5)
        bar.pack(fill="x")
        self.status = tk.Label(
            bar, text="● STOPPED — receiver is not running",
            fg="#a32626", font=("Segoe UI", 10, "bold")
        )
        self.status.pack(side="left")

        self.start_button = tk.Button(
            bar, text="Start receiver", command=self.start
        )
        self.start_button.pack(side="right", padx=(6, 0))
        self.stop_button = tk.Button(
            bar, text="Stop receiver", command=self.stop, state="disabled"
        )
        self.stop_button.pack(side="right")

        tools = tk.Frame(root, padx=14, pady=5)
        tools.pack(fill="x")
        tk.Button(tools, text="Refresh", command=self.refresh).pack(side="left")
        tk.Button(tools, text="Export CSV", command=self.export_csv).pack(side="left", padx=5)
        tk.Button(tools, text="Export TXT", command=self.export_txt).pack(side="left")
        tk.Button(tools, text="Clear database", command=self.clear_db).pack(side="left", padx=5)
        self.count_label = tk.Label(tools, text="")
        self.count_label.pack(side="right")

        tk.Label(
            root, text="Recent recorded activity",
            anchor="w", padx=14, font=("Segoe UI", 10, "bold")
        ).pack(fill="x")

        body = tk.Frame(root, padx=14, pady=6)
        body.pack(fill="both", expand=True)
        self.output = tk.Text(
            body, wrap="none", state="disabled",
            font=("Consolas", 10), height=18
        )
        yscroll = tk.Scrollbar(body, command=self.output.yview)
        xscroll = tk.Scrollbar(body, orient="horizontal", command=self.output.xview)
        self.output.configure(
            yscrollcommand=yscroll.set,
            xscrollcommand=xscroll.set
        )
        self.output.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        self.db_label = tk.Label(
            root, text=f"SQLite database: {self.db.db_path}",
            anchor="w", padx=14, fg="#555"
        )
        self.db_label.pack(fill="x", pady=(0, 8))

        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.root.after(100, self.drain_queue)

    def start(self):
        if self.running:
            return
        try:
            self.server = ThreadingHTTPServer((HOST, PORT), EventHandler)
            self.server.event_queue = self.event_queue
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Could not start receiver:\n{exc}")
            return

        self.server_thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.server_thread.start()
        self.running = True
        self.status.config(
            text=f"● LISTENING — http://{HOST}:{PORT}",
            fg="#16733b"
        )
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.running = False
        self.status.config(
            text="● STOPPED — receiver is not running",
            fg="#a32626"
        )
        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")

    def drain_queue(self):
        changed = False
        while True:
            try:
                event = self.event_queue.get_nowait()
            except queue.Empty:
                break
            try:
                self.db.insert_event(event)
                changed = True
            except Exception as exc:
                print(f"Database insert failed: {exc}")

        if changed:
            self.refresh()
        self.root.after(100, self.drain_queue)

    def refresh(self):
        rows = self.db.recent_events(500)
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")

        for row in rows:
            stamp = datetime.fromtimestamp(
                row["event_timestamp"] / 1000
            ).strftime("%Y-%m-%d %H:%M:%S")
            if row["event_type"] == "site_visit":
                line = f'{stamp}  SITE VISIT      {row["domain"]}'
            else:
                line = (
                    f'{stamp}  KEY TEST        {row["key_name"]!r}  '
                    f'{row["field_tag"]}/{row["field_type"]}  {row["domain"]}'
                )
            self.output.insert("end", line + "\n")

        self.output.configure(state="disabled")
        self.count_label.config(text=f"{self.db.count()} database records")

    def export_csv(self):
        self._export("csv")

    def export_txt(self):
        self._export("txt")

    def _export(self, kind):
        rows = self.db.recent_events(5000)
        if not rows:
            messagebox.showinfo(APP_TITLE, "The database is empty.")
            return

        path = filedialog.asksaveasfilename(
            defaultextension=f".{kind}",
            filetypes=[(f"{kind.upper()} files", f"*.{kind}")]
        )
        if not path:
            return

        fields = [
            "id", "event_type", "domain", "event_timestamp",
            "key_name", "field_tag", "field_type", "created_at"
        ]

        if kind == "csv":
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
        else:
            with open(path, "w", encoding="utf-8") as f:
                for row in rows:
                    f.write(" | ".join(str(row.get(k, "")) for k in fields) + "\n")

        messagebox.showinfo(APP_TITLE, f"Export saved:\n{path}")

    def clear_db(self):
        if not messagebox.askyesno(
            APP_TITLE, "Permanently delete all locally stored activity records?"
        ):
            return
        self.db.clear()
        self.refresh()

    def close(self):
        self.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MonitorApp(root)
    root.mainloop()
