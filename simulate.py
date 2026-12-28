"""Local-only, single-user lab simulator. Run on a trusted computer, never expose externally."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs
import secrets, subprocess, sys
from pathlib import Path

token = secrets.token_hex(24)
origin = "http://127.0.0.1:8773"
modes = "healthy short slow invalid denied blocked context retry timeout".split()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if (
            self.path == "/report"
            and self.headers.get("Host") == "127.0.0.1:8773"
            and Path("tracelens.html").exists()
        ):
            return self.report()
        if self.headers.get("Host") != "127.0.0.1:8773" or self.path != "/":
            return self.send_error(404)
        options = "".join(f"<option>{m}</option>" for m in modes)
        form = f"""<!doctype html><title>TraceLens AI | Live simulator</title>
  <style>body{{font:20px system-ui;color:#1a3248;background:#edf3f8;padding:6%}}select,button{{padding:15px;font:inherit}}button{{background:#174965;color:white;border:0}}</style>
  <h1>TraceLens AI · Live simulator</h1><p>Each run submits one signed synthetic request in us-east-1. AWS charges may apply.</p>
  <form method="post" action="/run"><input type=hidden name="csrf" value="{token}"><select name="mode">{options}</select> <button>Run one request</button></form>"""
        self.reply(form)

    def reply(self, text):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_POST(self):
        if (
            self.path != "/run"
            or self.headers.get("Origin") != origin
            or self.headers.get("Host") != "127.0.0.1:8773"
        ):
            return self.send_error(403)
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size < 512:
            return self.send_error(400)
        args = parse_qs(self.rfile.read(size).decode())
        if args.get("csrf") != [token]:
            return self.send_error(403)
        mode = args.get("mode", [""])[0]
        if mode not in modes:
            return self.send_error(400)
        for cmd in [["lab.py", mode], ["dashboard.py"]]:
            if subprocess.run([sys.executable] + cmd).returncode:
                return self.send_error(500, "See local terminal")
        self.send_response(303)
        self.send_header("Location", "/report#1/" + mode)
        self.end_headers()

    def report(self):
        self.reply(Path("tracelens.html").read_text())


if __name__ == "__main__":
    if not Path(".run/id").is_file():
        sys.exit("Deploy from this directory first")
    print(origin)
    HTTPServer(("127.0.0.1", 8773), Handler).serve_forever()
