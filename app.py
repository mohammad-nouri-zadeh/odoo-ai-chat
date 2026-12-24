"""Local web server for the demo: static UI plus a small JSON API. Run: python3 app.py"""
import json
import os
import pathlib
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import assistant
from odoo_api import Odoo, OdooError

ROOT = pathlib.Path(__file__).resolve().parent
STATIC = ROOT / "static"
MAX_BODY = 32 * 1024
TYPES = {".html": "text/html; charset=utf-8", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}


def load_env(path):
    """Read KEY=value lines into os.environ (variables already set win)."""
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def make_odoo():
    """A new client per request, so each request has its own list of calls."""
    return Odoo(os.environ.get("ODOO_URL", "http://127.0.0.1:18069"),
                os.environ.get("ODOO_DB", ""), os.environ.get("ODOO_API_KEY", ""))


class Handler(BaseHTTPRequestHandler):
    def host_is_local(self):
        """Only answer requests addressed to this machine: blocks DNS-rebinding pages."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.host_is_local():
            return self.send_json(403, {"error": "Richiesta non consentita"})
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/":
                self.send_file(STATIC / "index.html")
            elif path.startswith("/static/"):
                target = (STATIC / urllib.parse.unquote(path[len("/static/"):])).resolve()
                if not target.is_relative_to(STATIC) or not target.is_file():  # blocks ../ tricks
                    return self.send_json(404, {"error": "File non trovato"})
                self.send_file(target)
            elif path == "/api/status":
                try:
                    company, odoo_ok = make_odoo().company_name(), True
                except OdooError:
                    company, odoo_ok = "", False
                self.send_json(200, {"odoo": odoo_ok, "ai": assistant.ai_available(), "company": company,
                                     "currency": "EUR", "odoo_version": "19.0"})
            elif path == "/api/direct/top_customers":
                self.send_json(200, make_odoo().top_customers())
            elif path == "/api/direct/overdue_invoices":
                self.send_json(200, make_odoo().overdue_invoices())
            else:
                self.send_json(404, {"error": "Pagina non trovata"})
        except OdooError as error:
            self.send_json(502, {"error": str(error)})
        except Exception:  # never send a stack trace to the browser
            self.send_json(500, {"error": "Errore interno"})

    def do_POST(self):
        # A custom header can't be sent cross-site without CORS, so this blocks CSRF from other pages.
        if not self.host_is_local() or self.headers.get("X-Requested-With") != "odoo-ai-chat":
            return self.send_json(403, {"error": "Richiesta non consentita"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send_json(400, {"error": "Content-Length non valido"})
        if length < 0 or length > MAX_BODY:
            self.close_connection = True  # the unread body must not be parsed as the next request
            return self.send_json(413, {"error": "Richiesta troppo grande"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send_json(400, {"error": "JSON non valido"})
        if not isinstance(body, dict):
            return self.send_json(400, {"error": "JSON non valido"})
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/api/ask":
                question = body.get("question")
                if not isinstance(question, str) or not 0 < len(question.strip()) <= 500:
                    return self.send_json(400, {"error": "La domanda deve avere da 1 a 500 caratteri"})
                history = body.get("history") if isinstance(body.get("history"), list) else []
                self.send_json(200, assistant.ask(make_odoo(), question.strip(), history))
            elif path == "/api/confirm":
                fields = assistant.take_pending(str(body.get("id", "")))
                if fields is None:
                    return self.send_json(404, {"ok": False, "error": "Azione scaduta o già usata. Chiedi di nuovo."})
                record = make_odoo().create_lead(fields)
                self.send_json(200, {"ok": True, "record": record,
                                     "message": f"Lead «{record['name']}» creato in Odoo (ID {record['id']})."})
            elif path == "/api/cancel":
                assistant.cancel_pending(str(body.get("id", "")))
                self.send_json(200, {"ok": True})
            else:
                self.send_json(404, {"error": "Pagina non trovata"})
        except (OdooError, ValueError) as error:
            self.send_json(502, {"ok": False, "error": str(error)})
        except Exception:  # never send a stack trace to the browser
            self.send_json(500, {"error": "Errore interno"})


def main():
    load_env(ROOT / ".env")
    port = int(os.environ.get("APP_PORT", "8095"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Odoo AI chat: http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
