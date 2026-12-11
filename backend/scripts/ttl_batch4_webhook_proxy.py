from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import os

UPSTREAM = "http://127.0.0.1:8011/api/billing/v2/webhooks/paddle"
ROUTE = "/api/billing/v2/webhooks/paddle"
MAX_BODY = 262144
PORT = int(os.environ.get("TTL_BATCH4_WEBHOOK_PROXY_PORT", "8012"))


class Handler(BaseHTTPRequestHandler):
    server_version = "TTLBatch4WebhookProxy/1.0"

    def log_message(self, fmt, *args):
        # Never log webhook payloads, signatures, customer data, or identifiers.
        return

    def do_POST(self):
        if self.path != ROUTE:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if length <= 0 or length > MAX_BODY:
            self.send_error(413 if length > MAX_BODY else 400)
            return
        body = self.rfile.read(length)
        signature = self.headers.get("Paddle-Signature")
        if not signature:
            self.send_error(400)
            return
        request = Request(
            UPSTREAM, data=body, method="POST",
            headers={
                "Content-Type": self.headers.get("Content-Type", "application/json"),
                "Paddle-Signature": signature,
                "Content-Length": str(len(body)),
            },
        )
        try:
            with urlopen(request, timeout=15) as response:
                status = response.status
                payload = response.read(MAX_BODY + 1)
                content_type = response.headers.get("Content-Type", "application/json")
        except HTTPError as exc:
            status = exc.code
            payload = exc.read(MAX_BODY + 1)
            content_type = exc.headers.get("Content-Type", "application/json")
        except (URLError, TimeoutError, OSError):
            payload = b'{"detail":{"code":"acceptance_upstream_unavailable"}}'
            status = 503
            content_type = "application/json"
        if len(payload) > MAX_BODY:
            payload = b'{"detail":{"code":"acceptance_upstream_response_too_large"}}'
            status = 502
            content_type = "application/json"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/healthz":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_HEAD(self):
        self.send_error(405)

    def do_PUT(self):
        self.send_error(405)

    def do_DELETE(self):
        self.send_error(405)

    def do_OPTIONS(self):
        self.send_error(405)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"TTL_BATCH4_WEBHOOK_PROXY_LISTENING=127.0.0.1:{PORT}")
    print(f"TTL_BATCH4_WEBHOOK_ROUTE={ROUTE}")
    server.serve_forever()
