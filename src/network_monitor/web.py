"""Loopback HTTP origin for Tailscale Serve with a read-only dashboard."""
import json
import logging
import sqlite3
import threading
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .auth import Auth, DEFAULT_PASSWORD_FILE, LOGIN_RETRY_SECONDS, SESSION_SECONDS
from .db import Store

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent
ASSETS = {'/': ('templates/index.html','text/html; charset=utf-8'),
          '/static/style.css': ('static/style.css','text/css; charset=utf-8'),
          '/static/app.js': ('static/app.js','text/javascript; charset=utf-8')}
SESSION_COOKIE = '__Host-home_monitor_session'
HTML = 'text/html; charset=utf-8'
TEXT = 'text/plain; charset=utf-8'
MAX_FORM_BYTES = 4096


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16
    def __init__(self, addr, handler):
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(addr, handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10)
        return sock, addr

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def make_server(cfg, demo=False, clock=None, password_file=None):
    if not demo and password_file is None:
        password_file = DEFAULT_PASSWORD_FILE
    try:
        auth = Auth(password_file) if password_file is not None else None
    except FileNotFoundError as exc:
        raise ValueError(f'Password file missing at {password_file}. Run set-password first.') from exc
    store = Store(cfg)
    assets = {url: ((ROOT/path).read_bytes(), mime) for url,(path,mime) in ASSETS.items()}
    login_page = None
    logout_form = b''
    if auth is not None:
        login_page = (ROOT / 'templates/login.html').read_bytes()
        logout_form = b'<form method="post" action="/logout"><button class="auth-button">Sign out</button></form>'
    dashboard, mime = assets['/']
    assets['/'] = (dashboard.replace(b'<!-- logout -->', logout_form), mime)

    class Handler(BaseHTTPRequestHandler):
        server_version = 'HomeMonitor/0.1'
        sys_version = ''

        def log_message(self, fmt, *args):
            LOG.debug(fmt, *args)

        def reply(self, status, data, mime, headers=()):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'same-origin')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.send_header('Connection', 'close')
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)
            self.close_connection = True

        def session_token(self):
            try:
                cookie = SimpleCookie(self.headers.get('Cookie', '')).get(SESSION_COOKIE)
            except CookieError:
                return None
            return cookie.value if cookie else None

        def redirect(self, path, headers=()):
            self.reply(303, b'', TEXT, (('Location', path), *headers))

        def set_session(self, path, token='', max_age=0):
            cookie = (f'{SESSION_COOKIE}={token}; Path=/; Max-Age={max_age}; '
                      'Secure; HttpOnly; SameSite=Lax')
            self.redirect(path, (('Set-Cookie', cookie),))

        def show_login(self, status=200, error=b'', headers=()):
            message = b''
            if error:
                message = b'<p id="login-error" class="alert" role="alert">' + error + b'</p>'
            self.reply(status, login_page.replace(b'<!-- login-error -->', message), HTML, headers)

        def same_origin(self):
            origins = self.headers.get_all('Origin', [])
            hosts = self.headers.get_all('Host', [])
            if len(origins) != 1 or len(hosts) != 1 or not hosts[0]:
                return False
            host = hosts[0].lower()
            # Tailscale Serve preserves the original Host when proxying to our TCP listener.
            if origins[0] == f'https://{host}':
                return True
            return (host.split(':', 1)[0] in ('localhost', '127.0.0.1')
                    and origins[0] == f'http://{host}')

        def login(self):
            lengths = self.headers.get_all('Content-Length', [])
            if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                    or 'Transfer-Encoding' in self.headers):
                self.show_login(400, b'Invalid sign-in request.')
                return
            if len(lengths[0]) > len(str(MAX_FORM_BYTES)) or int(lengths[0]) > MAX_FORM_BYTES:
                self.show_login(413, b'Password is too long.')
                return
            if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                self.show_login(415, b'Invalid sign-in request.')
                return
            length = int(lengths[0])
            try:
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError('Incomplete form')
                fields = parse_qs(body.decode('utf-8'), strict_parsing=True, errors='strict',
                                  keep_blank_values=True, max_num_fields=1)
                password, = fields['password']
            except (OSError, ValueError, KeyError):
                self.show_login(400, b'Invalid sign-in request.')
                return
            verified = auth.verify(password)
            if verified is None:
                self.show_login(429, b'Try again in a moment.',
                                (('Retry-After', str(LOGIN_RETRY_SECONDS)),))
            elif not verified:
                self.show_login(401, b'Incorrect password.')
            else:
                self.set_session('/', auth.new_session(self.session_token()), SESSION_SECONDS)

        def do_GET(self):
            path = urlsplit(self.path).path
            if auth is not None and path not in ('/healthz', '/static/style.css'):
                signed_in = auth.valid_session(self.session_token())
                if path == '/login':
                    if signed_in:
                        self.redirect('/')
                    else:
                        self.show_login()
                    return
                if not signed_in:
                    if path == '/api/dashboard':
                        self.reply(401, b'{"error":"Sign-in required"}', 'application/json')
                    else:
                        self.redirect('/login')
                    return
            if path in assets:
                data,mime = assets[path]
                self.reply(200,data,mime)
            elif path == '/api/dashboard':
                try:
                    data = store.snapshot(clock() if clock else None)
                    data['demo'] = demo
                    self.reply(200,json.dumps(data,ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
                except (sqlite3.Error,OSError):
                    LOG.exception('Database unavailable')
                    self.reply(503,b'{"error":"Database temporarily unavailable"}','application/json')
            elif path == '/healthz':
                self.reply(200,b'ok\n','text/plain; charset=utf-8')
            else:
                self.reply(404,b'Not found\n','text/plain; charset=utf-8')

        do_HEAD = do_GET

        def do_POST(self):
            path = urlsplit(self.path).path
            if auth is None or path not in ('/login', '/logout'):
                self.method_not_allowed()
            elif not self.same_origin():
                self.reply(403, b'Forbidden origin\n', TEXT)
            elif path == '/login':
                self.login()
            else:
                auth.end_session(self.session_token())
                self.set_session('/login')

        def method_not_allowed(self):
            self.reply(405, b'Read-only dashboard\n', TEXT)

        do_PUT = do_PATCH = do_DELETE = method_not_allowed

    return LocalServer(('127.0.0.1',cfg.port), Handler)
