"""Loopback integration tests, against an ephemeral instance of our own server."""
from contextlib import contextmanager
import http.client
import json
import re
import socket
import threading
import unittest
from unittest.mock import patch

from tests.test_scoreboard_summary import section
from tests.test_scoreboard_upload import pack
from vg.scoreboard import server
from vg.scoreboard.upload import MIME, MAX_BODY, Refusal


@contextmanager
def loopback():
    with server.LocalServer() as app:
        thread = threading.Thread(target=app.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield app
        finally:
            app.shutdown()
            thread.join(timeout=5)


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = cls.enterClassContext(loopback())
        cls.url = cls.app.url
        cls.body = pack([('one.0.vgr', section())])

    def call(self, method='GET', path='/', body=b'', *, add=(), omit=(), sent=None):
        c = http.client.HTTPConnection(*self.app.server_address, timeout=20)
        try:
            c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            headers = {'Host': self.url[7:]}
            if method == 'POST':
                headers.update({'Origin': self.url, 'Content-Type': MIME,
                                'X-VGR-Session': self.app.token, 'Content-Length': str(len(body))})
            for key, val in headers.items():
                if key not in omit:
                    c.putheader(key, val)
            for key, val in add:
                c.putheader(key, val)
            c.endheaders(body if sent is None else sent)
            if sent is not None:
                c.sock.shutdown(socket.SHUT_WR)
            r = c.getresponse()
            return r.status, r.headers, r.read()
        finally:
            c.close()

    def test_pages_are_local_only_noncacheable_and_session_scoped(self):
        self.assertEqual(self.app.server_address[0], '127.0.0.1')
        self.assertEqual(self.url, f'http://127.0.0.1:{self.app.server_port}')
        with server.LocalServer() as other:
            self.assertNotEqual(other.token, self.app.token)
        for path, mime in [('/', 'text/html'), ('/board.css', 'text/css'),
                           ('/board.js', 'text/javascript'), ('/example.json', 'application/json')]:
            status, h, data = self.call(path=path)
            self.assertEqual(status, 200)
            self.assertEqual(h.get_content_type(), mime)
            self.assertEqual(h.get('Cache-Control'), 'no-store')
            self.assertEqual(h.get('Cross-Origin-Resource-Policy'), 'same-origin')
            self.assertEqual(h.get('Referrer-Policy'), 'no-referrer')
            self.assertIn("frame-ancestors 'none'", h['Content-Security-Policy'])
            self.assertIn("connect-src 'self'", h['Content-Security-Policy'])
            self.assertNotIn("unsafe-inline", h['Content-Security-Policy'])
            self.assertNotIn('Set-Cookie', h)
            self.assertNotIn('Access-Control-Allow-Origin', h)
            self.assertNotIn('Python', h.get('Server', ''))
            self.assertEqual(self.app.token.encode() in data, path == '/')
            if path == '/':
                token = re.search(rb'name="vgr-session" content="([^"]+)"', data).group(1)
                self.assertEqual(token.decode(), self.app.token)

    def test_assets_are_allowlisted_and_errors_never_echo_request_lines(self):
        for path in ('/../secret', '/%2e%2e/secret', '/?secret', '/.git/config', '/api/scoreboard',
                     '/example.json?secret', '/board.js/secret', '//board.js'):
            status, _, data = self.call(path=path)
            self.assertIn(status, (400, 404))
            self.assertNotIn(b'secret', data)
            self.assertNotIn(self.app.token.encode(), data)
        for method in ('OPTIONS', 'HEAD', 'DELETE', 'TRACE', 'PRIVATE_METHOD'):
            status, _, data = self.call(method, '/secret')
            self.assertIn(status, (405, 501))
            self.assertNotIn(b'secret', data)
            self.assertNotIn(method.encode(), data)

    def test_no_cross_origin_or_untrusted_host_can_read_or_post(self):
        with patch.object(server, 'decode') as decode:
            for key, wrong in [('Host', 'localhost'), ('Host', '127.0.0.1:1'),
                               ('Origin', 'null'), ('Origin', 'https://invalid.example'),
                               ('Sec-Fetch-Site', 'cross-site'), ('Sec-Fetch-Site', 'same-site'),
                               ('X-VGR-Session', 'wrong'), ('X-VGR-Session', '\xff')]:
                for omit in [(key,), ()]:
                    for method in (['POST'] if key == 'X-VGR-Session' else ['GET', 'POST']):
                        path = '/' if method == 'GET' else '/api/scoreboard'
                        s, _, d = self.call(method, path, add=[(key, wrong)], omit=omit)
                        self.assertEqual(s, 403)
                        self.assertNotIn(self.app.token.encode(), d)
            for missing in ('Host', 'Origin', 'X-VGR-Session'):
                s, _, _ = self.call('POST', '/api/scoreboard', omit=[missing])
                self.assertEqual(s, 403)
            self.assertEqual(self.call('GET', omit=['Host'])[0], 403)
            decode.assert_not_called()

    def test_framing_limits_and_short_body_fail_before_worker(self):
        with patch.object(server, 'decode') as decode:
            for missing, add, expected in [
                ('Content-Length', [], 411),
                ('Content-Length', [('Content-Length', '-1')], 400),
                ('Content-Length', [('Content-Length', '1,2')], 400),
                ('Content-Length', [('Content-Length', str(MAX_BODY+1))], 413),
                ('Content-Length', [('Content-Length', '9' * 5000)], 413),
                ('Content-Type', [('Content-Type', 'text/plain')], 415),
                ('Content-Type', [], 415),
                (None, [('Content-Length', '0')], 400),
                (None, [('Content-Type', MIME)], 415),
                (None, [('Expect', '100-continue')], 400),
                (None, [('Content-Encoding', 'gzip')], 400),
                (None, [('Transfer-Encoding', 'chunked')], 400),
            ]:
                s, _, _ = self.call('POST', '/api/scoreboard', add=add, omit=[missing])
                self.assertEqual(s, expected, add)
            for sent in (b'', b'a'):
                s, _, _ = self.call('POST', '/api/scoreboard', b'full body', sent=sent)
                self.assertEqual(s, 400)
            self.assertEqual(self.call('POST', '/secret')[0], 404)
            self.assertEqual(self.call('POST', '/api/scoreboard')[0], 400)
            decode.assert_not_called()

    def test_busy_failed_and_valid_inputs_release_upload_slot(self):
        do = lambda: self.call('POST', '/api/scoreboard', self.body,
                               add=[('Sec-Fetch-Site', 'same-origin')])
        with self.app.job:
            self.assertEqual(do()[0], 429)
        for reason, expected in [('malformed', 422), ('worker', 500), ('timeout', 504),
                                 ('mixed', 422), ('limit', 413)]:
            with patch.object(server, 'decode', side_effect=Refusal(reason)):
                status, _, data = do()
                self.assertEqual((status, json.loads(data)), (expected, {'error': reason}))
        status, h, data = do()
        self.assertEqual(status, 200)
        self.assertEqual(h['Cache-Control'], 'no-store')
        self.assertEqual(h.get_content_type(), 'application/json')
        self.assertNotIn(self.app.token.encode(), data)
        self.assertNotIn(b'Example', data)
        self.assertEqual(json.loads(data)['ending'], 'missing')
        self.assertEqual(self.call('POST', '/api/scoreboard', b'wrong file')[0], 400)

    def test_retry_after_error_response_does_not_see_a_finished_job_as_busy(self):
        # Keep the first handler on the stack after the client receives the
        # complete error. Only reading and decoding should own the job slot.
        send = server._Handler._send
        for body, sent, next_body, retry, expected in (
            (b'full body', b'', b'full body', b'a', 400),
            (b'wrong file', None, self.body, None, 200),
        ):
            with self.subTest(expected=expected):
                replied = threading.Event()
                resume = threading.Event()
                resumed = threading.Event()

                def pause_after_reply(handler, *args):
                    send(handler, *args)
                    if handler.server is self.app:
                        replied.set()
                        if resume.wait(25):
                            resumed.set()

                try:
                    with patch.object(server._Handler, '_send', pause_after_reply):
                        first = self.call('POST', '/api/scoreboard', body, sent=sent)
                        self.assertEqual(first[0], 400)
                        self.assertTrue(replied.wait(5))
                    second = self.call('POST', '/api/scoreboard', next_body, sent=retry)
                finally:
                    resume.set()
                self.assertTrue(resumed.wait(5))
                self.assertTrue(self.app.job.acquire(timeout=5))
                self.app.job.release()
                self.assertEqual(second[0], expected)

    def test_one_header_and_body_budget_does_not_restart_on_progress(self):
        sender, receiver = socket.socketpair()
        with sender, receiver, patch.object(server, 'monotonic', side_effect=[0, 1, 29, 31]):
            reader = server._TimedReader(receiver)
            sender.sendall(b'abc')
            with reader:
                self.assertEqual(reader.read(1), b'a')
                self.assertEqual(receiver.gettimeout(), server.IDLE_SECONDS)
                self.assertEqual(reader.read(1), b'b')
                self.assertEqual(receiver.gettimeout(), 1)
                with self.assertRaises(TimeoutError):
                    reader.read(1)

    def test_slow_read_expires_and_frees_worker(self):
        with patch.object(server, 'READ_DEADLINE', 0.2):
            with socket.create_connection(self.app.server_address, timeout=5) as s:
                headers = ['POST /api/scoreboard HTTP/1.1', 'Host: ' + self.url[7:],
                           'Origin: ' + self.url, 'X-VGR-Session: ' + self.app.token,
                           'Content-Type: ' + MIME, 'Content-Length: 20']
                s.sendall(('\r\n'.join(headers) + '\r\n\r\nx').encode())
                # The deadline can surface as EOF or a connection error.
                try:
                    while s.recv(4096):
                        pass
                except ConnectionError:
                    pass
        self.assertTrue(self.app.job.acquire(timeout=2))
        self.app.job.release()

    def test_one_command_opens_only_its_loopback_url(self):
        called = threading.Event()
        opened = []
        def browser(url):
            opened.append(url)
            called.set()
        def stop(app):
            self.assertTrue(called.wait(3))
            self.assertEqual(opened, [app.url])
            raise KeyboardInterrupt
        with patch.object(server.webbrowser, 'open_new_tab', browser), \
                patch.object(server.LocalServer, 'serve_forever', stop), \
                patch('builtins.print'):
            self.assertEqual(server.main([]), 0)
        with patch.object(server.webbrowser, 'open_new_tab') as browser_mock, \
                patch.object(server.LocalServer, 'serve_forever'), patch('builtins.print'):
            self.assertEqual(server.main(['--no-browser']), 0)
            browser_mock.assert_not_called()
