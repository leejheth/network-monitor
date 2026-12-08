"""Password verification and sessions for the local dashboard."""

import hashlib
import hmac
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

DEFAULT_PASSWORD_FILE = Path('/etc/home-network-monitor/password.hash')
MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_BYTES = 1024
SESSION_SECONDS = 8 * 60 * 60
LOGIN_RETRY_SECONDS = 2
MAX_SESSIONS = 64


def password_digest(password, salt):
    # scrypt-v1 uses OWASP's 32 MiB profile. Keep these parameters versioned.
    return hashlib.scrypt(password, salt=salt, n=2**15, r=8, p=3,
                          maxmem=64 * 1024 * 1024, dklen=32)


def set_password(path, group=None):
    with warnings.catch_warnings():
        warnings.simplefilter('error', GetPassWarning)
        try:
            password = getpass(f'Dashboard password (at least {MIN_PASSWORD_CHARS} characters): ')
            if len(password) < MIN_PASSWORD_CHARS or len(password.encode('utf-8')) > MAX_PASSWORD_BYTES:
                raise ValueError(f'Password must be at least {MIN_PASSWORD_CHARS} characters '
                                 f'and at most {MAX_PASSWORD_BYTES} UTF-8 bytes')
            if password != getpass('Confirm password: '):
                raise ValueError('Passwords do not match')
        except (GetPassWarning, EOFError) as exc:
            raise ValueError('Run set-password in an interactive terminal') from exc

    salt = secrets.token_bytes(16)
    digest = password_digest(password.encode('utf-8'), salt)
    with tempfile.NamedTemporaryFile(mode='w', encoding='ascii', dir=path.parent,
                                     delete=False) as file:
        staged = Path(file.name)
        try:
            file.write(f'scrypt-v1${salt.hex()}${digest.hex()}\n')
            if group is not None:
                shutil.chown(staged, group=group)
                os.fchmod(file.fileno(), 0o640)
            file.close()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


class Auth:
    def __init__(self, path):
        with path.open('rb') as file:
            record = file.read(128)
        match = re.fullmatch(rb'scrypt-v1\$([0-9a-f]{32})\$([0-9a-f]{64})\n?', record)
        if not match:
            raise ValueError(f'Invalid password file at {path}. Run set-password to recreate it.')
        salt, digest = match.groups()
        self.salt = bytes.fromhex(salt.decode('ascii'))
        self.digest = bytes.fromhex(digest.decode('ascii'))
        self.password_lock = threading.Lock()
        self.next_attempt = 0
        self.session_lock = threading.Lock()
        self.sessions = {}

    def verify(self, password):
        # Serve proxies through loopback. Limit guesses globally and run one hash at a time.
        if not self.password_lock.acquire(blocking=False):
            return None
        try:
            if time.monotonic() < self.next_attempt:
                return None
            encoded = password.encode('utf-8')
            if len(encoded) <= MAX_PASSWORD_BYTES:
                digest = password_digest(encoded, self.salt)
                if hmac.compare_digest(digest, self.digest):
                    return True
            self.next_attempt = time.monotonic() + LOGIN_RETRY_SECONDS
            return False
        finally:
            self.password_lock.release()

    def new_session(self, previous_token):
        token = secrets.token_urlsafe(32)
        with self.session_lock:
            now = time.monotonic()
            self.sessions.pop(previous_token, None)
            self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            if len(self.sessions) >= MAX_SESSIONS:
                del self.sessions[next(iter(self.sessions))]
            self.sessions[token] = now + SESSION_SECONDS
        return token

    def valid_session(self, token):
        with self.session_lock:
            if self.sessions.get(token, 0) > time.monotonic():
                return True
            self.sessions.pop(token, None)
            return False

    def end_session(self, token):
        with self.session_lock:
            self.sessions.pop(token, None)
