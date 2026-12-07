"""Read-only, loopback-only HTTP application, intended for Tailscale Serve.
Not a general-purpose public HTTP server. No upload, mutation or file browsing.
"""
import json
import logging
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .db import Store

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent
ASSETS = {'/': ('templates/index.html','text/html; charset=utf-8'),
          '/static/style.css': ('static/style.css','text/css; charset=utf-8'),
          '/static/app.js': ('static/app.js','text/javascript; charset=utf-8')}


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


def make_server(cfg, demo=False, clock=None):
    store = Store(cfg)
    assets = {url: ((ROOT/path).read_bytes(), mime) for url,(path,mime) in ASSETS.items()}

    class Handler(BaseHTTPRequestHandler):
        server_version = 'HomeMonitor/0.1'
        sys_version = ''

        def log_message(self, fmt, *args):
            LOG.debug(fmt, *args)

        def reply(self, status, data, mime):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.send_header('Connection','close')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)
            self.close_connection = True

        def do_GET(self):
            path = urlsplit(self.path).path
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
            self.reply(405,b'Read-only service\n','text/plain; charset=utf-8')
        do_PUT = do_PATCH = do_DELETE = do_POST

    return LocalServer(('127.0.0.1',cfg.port), Handler)
