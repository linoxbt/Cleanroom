"""Toy service for factory tests only (not product code). Counter kept in memory."""
import http.server

COUNT = 0


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/count":
            return self._send(200, str(COUNT).encode())
        return self._send(200 if self.path == "/" else 404, b"toy")

    def do_POST(self):
        global COUNT
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        COUNT += 1
        return self._send(200, str(COUNT).encode())


http.server.ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
