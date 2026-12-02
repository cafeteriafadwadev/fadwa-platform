"""Servidor HTTP de platform con la biblioteca estándar."""
from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend.app import Platform

PLATFORM = Platform()


class Handler(BaseHTTPRequestHandler):
    server_version = "fadwa-platform"

    def _serve(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(n, 70_000)) if n <= 70_000 else b"x" * 70_000
        status, headers, data = PLATFORM.handle(self.command, self.path, dict(self.headers), body)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_OPTIONS = _serve

    def log_message(self, fmt, *args):  # sin cuerpos ni cabeceras en logs
        print(f"{self.command} {self.path.split('?')[0]}", flush=True)


def main() -> None:
    PLATFORM.load_seed() if os.environ.get("SEED_SYNTHETIC", "1") == "1" else None
    port = int(os.environ.get("PORT", "8080"))
    print(f"fadwa-platform en :{port} (memoria, catalogo sintetico={os.environ.get('SEED_SYNTHETIC', '1')})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
