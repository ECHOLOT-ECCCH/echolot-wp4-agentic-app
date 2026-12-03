"""The NeoWiki in memory (``neowiki_fake.person_wiki``) as an HTTP server, for the browser smoke
check (docs/PLAN.md M7.7). In apps/server:
``uv run python -m tests.neowiki_fake_server --port 8765``, then
``ECHO_NEOWIKI_URL=http://127.0.0.1:8765/w``. ``GET /_writes`` lists the writes it took and
``GET /_healthz`` answers when it is up."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from .neowiki_fake import person_wiki

SKIPPED_HEADERS = {"content-length", "transfer-encoding", "connection"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    port = parser.parse_args().port
    wiki = person_wiki()

    class Handler(BaseHTTPRequestHandler):
        def _serve(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            if self.path in ("/_writes", "/_healthz"):
                data = json.dumps(wiki.writes if self.path == "/_writes" else "ok").encode()
                self._send(200, {"Content-Type": "application/json"}, data)
                return
            request = httpx.Request(
                self.command,
                f"http://127.0.0.1:{port}{self.path}",
                headers=list(self.headers.items()),
                content=body,
            )
            response = wiki.handler(request)
            headers = [
                (k, v)
                for k, v in response.headers.multi_items()
                if k.lower() not in SKIPPED_HEADERS
            ]
            self._send(response.status_code, headers, response.content)

        def _send(
            self, code: int, headers: list[tuple[str, str]] | dict[str, str], data: bytes
        ) -> None:
            self.send_response(code)
            for key, value in headers.items() if isinstance(headers, dict) else headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_DELETE = _serve

        def log_message(self, format: str, *args: object) -> None:  # quiet
            pass

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
