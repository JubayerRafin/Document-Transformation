"""Sign-in for the TransformX website: one password or PIN shared by everyone who may use it.

There are no user accounts: whoever knows the password signs in and sees every job. Set it on the
server with

    python3 tools/service/site_access.py set       # asks twice; at least 6 characters (a 6-digit PIN works)
    python3 tools/service/site_access.py status    # is a password set, and where
    python3 tools/service/site_access.py clear     # remove it: the website is open again

`set` stores only a salted scrypt hash, in TRANSFORMX_PASSWORD_FILE (default
/workspace/transformx-password, or configs/site-password when there is no /workspace), readable by
its owner only. A change takes effect at once, without a restart, and signs everyone out.
TRANSFORMX_PASSWORD (the password itself, in the environment) still works and wins over the file.

Signing in gives the browser a session cookie (HttpOnly, SameSite=Strict) that lasts
TRANSFORMX_SESSION_HOURS (12) hours; sessions live in memory, so a restart signs everyone out.
After 5 wrong tries from one address, signing in from it waits 1 minute, then 2, 4, ... up to 15.
Scripts may send the password with HTTP basic authentication instead (any user name).
"""
import argparse
import getpass
import hashlib
import hmac
import os
import secrets
import sys
import threading
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
MIN_LENGTH = 6
FREE_TRIES = 5
MAX_WAIT = 15 * 60
COOKIE = 'tx_session'


def default_file():
    configured = os.environ.get('TRANSFORMX_PASSWORD_FILE')
    if configured:
        return Path(configured)
    return Path('/workspace/transformx-password') if Path('/workspace').is_dir() else PROJECT / 'configs' / 'site-password'


def hash_secret(secret, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(secret.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f'scrypt$16384$8$1${salt.hex()}${digest.hex()}'


def matches(secret, stored):
    try:
        kind, n, r, p, salt, digest = stored.split('$')
        if kind != 'scrypt':
            return False
        given = hashlib.scrypt(secret.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                               dklen=len(digest) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(given.hex(), digest)


class SignInRefused(Exception):
    def __init__(self, code, status, wait=0):
        super().__init__(code)
        self.code, self.status, self.wait = code, status, wait


class Access:
    """Who may use the website: the password check, sessions and the wait after wrong tries."""

    def __init__(self, password=None, file=None, session_hours=None):
        self.password = os.environ.get('TRANSFORMX_PASSWORD', '') if password is None else password
        self.file = Path(file) if file else default_file()
        hours = session_hours if session_hours is not None else float(os.environ.get('TRANSFORMX_SESSION_HOURS', '12'))
        self.session_seconds = max(60, int(hours * 3600))
        self.sessions = {}        # token -> (expires, fingerprint, csrf)
        self.failures = {}        # address -> (wrong tries in a row, may try again at)
        self.lock = threading.Lock()

    def stored(self):
        """('plain', password) from the environment, ('hash', line) from the file, or None."""
        if self.password:
            return ('plain', self.password)
        try:
            line = self.file.read_text(encoding='utf-8').strip()
        except OSError:
            return None
        return ('hash', line) if line else None

    def enabled(self):
        return self.stored() is not None

    @staticmethod
    def fingerprint(record):
        return hashlib.sha256(repr(record).encode()).hexdigest()

    def correct(self, given, record):
        if record[0] == 'plain':
            return hmac.compare_digest(given.encode(), record[1].encode())
        return matches(given, record[1])

    def check(self, address, given):
        """True when `given` is the password; wrong tries count and make the address wait."""
        record = self.stored()
        if record is None:
            return True
        now = time.time()
        with self.lock:
            tries, until = self.failures.get(address, (0, 0))
            if until > now:
                raise SignInRefused('TOO_MANY_ATTEMPTS', 429, int(until - now) + 1)
        if isinstance(given, str) and given and self.correct(given, record):
            with self.lock:
                self.failures.pop(address, None)
            return True
        with self.lock:
            tries, _ = self.failures.get(address, (0, 0))
            tries += 1
            wait = 0 if tries < FREE_TRIES else min(MAX_WAIT, 60 * 2 ** (tries - FREE_TRIES))
            self.failures[address] = (tries, now + wait)
            if len(self.failures) > 10000:  # forget the oldest addresses rather than grow without end
                for key in sorted(self.failures, key=lambda k: self.failures[k][1])[:5000]:
                    del self.failures[key]
        return False

    def sign_in(self, address, given):
        """A new session (token, csrf) for the right password; SignInRefused otherwise."""
        if not self.check(address, given):
            raise SignInRefused('INVALID_LOGIN', 401)
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        with self.lock:
            now = time.time()
            for old in [t for t, s in self.sessions.items() if s[0] <= now]:
                del self.sessions[old]
            self.sessions[token] = (now + self.session_seconds, self.fingerprint(self.stored()), csrf)
        return token, csrf

    def session(self, token):
        """The session's CSRF token while it is valid; None when it expired or the password changed."""
        if not token:
            return None
        with self.lock:
            entry = self.sessions.get(token)
        if not entry:
            return None
        expires, fingerprint, csrf = entry
        if expires <= time.time() or fingerprint != self.fingerprint(self.stored()):
            with self.lock:
                self.sessions.pop(token, None)
            return None
        return csrf

    def sign_out(self, token):
        with self.lock:
            self.sessions.pop(token, None)


def write_password(file, secret):
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(file.name + '.new')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(hash_secret(secret) + '\n')
    os.replace(temporary, file)
    if os.name == 'posix':
        os.chmod(file, 0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['set', 'clear', 'status'])
    parser.add_argument('--file', help='Where the password hash is kept (default: %(default)s).',
                        default=str(default_file()))
    args = parser.parse_args()
    file = Path(args.file)
    if args.action == 'status':
        if os.environ.get('TRANSFORMX_PASSWORD'):
            print('A password is set in TRANSFORMX_PASSWORD (it wins over the file).')
        elif Access(password='', file=file).enabled():
            print(f'A password is set ({file}).')
        else:
            print(f'No password: anyone who reaches the website can use it ({file} does not exist).')
        return
    if args.action == 'clear':
        file.unlink(missing_ok=True)
        print(f'Password removed ({file}). Anyone who reaches the website can use it now.')
        return
    if not sys.stdin.isatty():
        sys.exit('Run this in a terminal: it asks for the password, which is never shown.')
    first = getpass.getpass(f'New password or PIN (at least {MIN_LENGTH} characters): ')
    if len(first) < MIN_LENGTH:
        sys.exit(f'Too short: use at least {MIN_LENGTH} characters. Nothing changed.')
    if getpass.getpass('Again: ') != first:
        sys.exit('The two entries differ. Nothing changed.')
    write_password(file, first)
    print(f'Password set ({file}). It applies at once; everyone signed in must sign in again.')


if __name__ == '__main__':
    main()
