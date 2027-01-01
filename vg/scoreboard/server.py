"""Small local viewer. No general file serving, client storage or network lookups."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import io
import json
import secrets
from socketserver import TCPServer
import threading
from time import monotonic
import webbrowser

from .summary import Refusal
from .upload import MAX_BODY, MIME, decode


READ_DEADLINE = 30
IDLE_SECONDS = 10
MAX_CONNECTIONS = 8
_ASSETS = {
    '/': ('index.html', 'text/html'),
    '/board.css': ('board.css', 'text/css'),
    '/board.js': ('board.js', 'text/javascript'),
    '/example.json': ('example.json', 'application/json'),
}
_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
           "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")


class LocalServer(ThreadingHTTPServer):
    """Never bind a user-supplied host. Limit open sockets and run one job at a time."""
    allow_reuse_address = False
    daemon_threads = False
    request_queue_size = MAX_CONNECTIONS

    def __init__(self):
        self.token = secrets.token_urlsafe(32)
        self.job = threading.Lock()
        self.connections = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(('127.0.0.1', 0), _Handler)
        self.host = f'127.0.0.1:{self.server_port}'
        self.url = f'http://{self.host}'

    def server_bind(self):
        # HTTPServer normally does a reverse lookup to set server_name.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def process_request(self, request, client_address):
        if not self.connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()

    def handle_error(self, request, client_address):
        # Do not log request lines, headers, form contents or native exceptions.
        pass


class _TimedReader(io.RawIOBase):
    """One deadline for both headers and body, even when bytes trickle in."""

    def __init__(self, connection):
        self.connection = connection
        self.deadline = monotonic() + READ_DEADLINE

    def readable(self):
        return True

    def readinto(self, buffer):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        self.connection.settimeout(min(IDLE_SECONDS, remaining))
        return self.connection.recv_into(buffer)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def setup(self):
        super().setup()
        # Replace the default input buffer before reading even the request line.
        self.rfile.close()
        self.rfile = io.BufferedReader(_TimedReader(self.connection))

    def log_message(self, *args):
        pass

    def _send(self, status, mime, data):
        self.close_connection = True
        self.connection.settimeout(IDLE_SECONDS)
        self.send_response_only(status)
        for key, value in {
            'Connection': 'close',
            'Content-Type': mime + '; charset=utf-8',
            'Content-Length': str(len(data)),
            'Cache-Control': 'no-store',
            'Content-Security-Policy': _POLICY,
            'Referrer-Policy': 'no-referrer',
            'Cross-Origin-Resource-Policy': 'same-origin',
            'X-Frame-Options': 'DENY',
            'X-Content-Type-Options': 'nosniff',
        }.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _json(self, status, data):
        self._send(status, 'application/json', json.dumps(data, allow_nan=False).encode('ascii'))

    def send_error(self, code, message=None, explain=None):
        self._json(code, {'error': 'input'})

    def _permit(self, *, upload=False):
        # Exact authority prevents DNS rebinding. No CORS, form submission,
        # cross-origin reads or ambiguous duplicate headers.
        values = self.headers.get_all
        if (self.headers.defects or self.request_version not in ('HTTP/1.0', 'HTTP/1.1')
                or self.requestline != f'{self.command} {self.path} {self.request_version}'
                or any(k in self.headers for k in ('Transfer-Encoding', 'Content-Encoding', 'Expect'))):
            self.send_error(400)
            return False
        origins = values('Origin', [])
        sites = values('Sec-Fetch-Site', [])
        tokens = values('X-VGR-Session', [])
        if (values('Host') != [self.server.host]
                or ((upload or origins) and origins != [self.server.url])
                or (sites and sites != ['same-origin'] and (upload or sites != ['none']))
                or (upload and (len(tokens) != 1 or not tokens[0].isascii()
                                or not secrets.compare_digest(tokens[0], self.server.token)))):
            self._json(403, {'error': 'session'})
            return False
        return True

    def do_GET(self):
        if not self._permit():
            return
        if self.path not in _ASSETS:
            return self.send_error(404)
        asset, mime = _ASSETS[self.path]
        data = files('vg.scoreboard').joinpath('assets', asset).read_bytes()
        if self.path == '/':
            data = data.replace(b'__SESSION__', self.server.token.encode('ascii'))
        self._send(200, mime, data)

    def do_POST(self):
        if not self._permit(upload=True):
            return
        if self.path != '/api/scoreboard':
            return self.send_error(404)
        if self.headers.get_all('Content-Type') != [MIME]:
            return self.send_error(415)
        lengths = self.headers.get_all('Content-Length', [])
        if not lengths:
            return self.send_error(411)
        size = lengths[0]
        if len(lengths) != 1 or not size.isascii() or not size.isdecimal():
            return self.send_error(400)
        if len(size) > len(str(MAX_BODY)) or int(size) > MAX_BODY:
            return self._json(413, {'error': 'limit'})
        if int(size) < 4:
            return self.send_error(400)
        if not self.server.job.acquire(blocking=False):
            return self._json(429, {'error': 'busy'})
        try:
            status, result = self._read_scoreboard(int(size))
        finally:
            self.server.job.release()
        # A client can retry as soon as it receives any response, including an error.
        self._json(status, result)

    def _read_scoreboard(self, size):
        body = self.rfile.read(size)
        if len(body) != size:
            return 400, {'error': 'input'}
        try:
            return 200, decode(body)
        except Refusal as exc:
            reason = str(exc)
            status = {'input': 400, 'limit': 413, 'timeout': 504, 'worker': 500}.get(reason, 422)
            return status, {'error': reason}


def _open(url):
    try:
        webbrowser.open_new_tab(url)
    except (OSError, webbrowser.Error):
        pass  # The address is also printed for a manual start.


def main(argv=None):
    parser = argparse.ArgumentParser(prog='vgr-web', description='View one local VGR scoreboard.')
    parser.add_argument('--no-browser', action='store_true', help='Only print the local address')
    args = parser.parse_args(argv)
    try:
        app = LocalServer()
    except OSError:
        parser.error('Cannot start the local viewer on 127.0.0.1')
    with app:
        print(app.url, flush=True)
        print('VGR - Open the address above to view a replay. Press Ctrl+C to stop.', flush=True)
        if not args.no_browser:
            threading.Thread(target=_open, args=(app.url,), daemon=True).start()
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
