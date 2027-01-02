"""Shows the downloaded chats on a page in the browser, and saves the reader's notes. Only on this laptop."""

import json
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from monitoring.folder import Folder

FILES = {"/": ("index.html", "text/html"), "/page.js": ("page.js", "text/javascript")}
READABLE = ("records", "samples", "annotations", "suggestions", "patterns", "judgements")

# What visitors wrote is shown here, so the page runs nothing but its own script and loads nothing from elsewhere
POLICY = (
    "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; img-src data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def handler_for(folder: Folder) -> type[BaseHTTPRequestHandler]:
    saving = threading.Lock()  # two tabs at the same moment

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _is_local(self) -> bool:
            """Another website can't reach the page, not even with a name that points to this laptop"""
            return self.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")

        def _reply(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", POLICY)
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, content: Any) -> None:
            self._reply(status, json.dumps(content, ensure_ascii=False).encode(), "application/json")

        def do_GET(self) -> None:
            name = self.path.removeprefix("/api/")
            if not self._is_local():
                self._json(403, {"error": "only on this laptop"})
            elif self.path in FILES:
                file, kind = FILES[self.path]
                self._reply(200, (Path(__file__).parent / "page" / file).read_bytes(), kind)
            elif self.path.startswith("/api/") and name in READABLE:
                self._json(200, folder.load(name))
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            # Only our own page can send JSON: a form on another website can't
            if not self._is_local() or self.headers.get("Content-Type") != "application/json":
                self._json(403, {"error": "refused"})
                return
            if self.path != "/api/annotations":
                self._json(404, {"error": "not found"})
                return
            new = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            with saving:
                saved = folder.load("annotations")
                is_current = new["version"] == saved["version"]  # if not, another tab has saved since
                if is_current:
                    new["version"] += 1
                    folder.save("annotations", new)
            self._json(200 if is_current else 409, {"version": new["version"]} if is_current else saved)

    return Handler
