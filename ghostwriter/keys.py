"""Cloudflare's public keys, used to check the signature of every token (doors.py). A container of its own fetches them, because
the one with the login can't even look up a hostname."""
import asyncio
import contextlib
import http.client
import json
import os
import sys
import urllib.request

import jwt

from . import paths

HOUR, MINUTE = 3600, 60


class Keys:
    """Cloudflare's public keys for the owner's team, from the file that keep() writes."""
    def __init__(self, path):
        self.path, self.at, self.have = path, None, {}

    def __call__(self, number):
        """The key with this id, or None."""
        with contextlib.suppress(OSError, ValueError, jwt.PyJWTError):
            if (at := os.stat(self.path).st_mtime_ns) != self.at:
                with open(self.path, encoding='utf-8') as file:
                    self.have = {k.key_id: k for k in jwt.PyJWKSet.from_dict(json.load(file)).keys}
                self.at = at
        return self.have.get(number)


async def keep():
    """Fetches those keys every hour (they change every few weeks). If the answer is unreadable, the old ones stay."""
    team, path = os.environ.get('GHOSTWRITER_TEAM', ''), os.environ.get('GHOSTWRITER_KEYS') or paths.KEYS
    if not team:
        sys.exit('GHOSTWRITER_TEAM is not set')

    def fetch():
        with urllib.request.urlopen(f'https://{team}.cloudflareaccess.com/cdn-cgi/access/certs', timeout=30) as found:
            text = found.read(1 << 20)
        jwt.PyJWKSet.from_dict(json.loads(text))                # raises an error if there is no key in it
        with open(f'{path}.new', 'wb') as file:
            os.chmod(file.fileno(), 0o640)                      # the server reads it through its group
            file.write(text)
        os.replace(f'{path}.new', path)
    while True:
        try:
            await asyncio.to_thread(fetch)
            print('keys: up to date', flush=True)
            wait = HOUR
        except (OSError, http.client.HTTPException, ValueError, AttributeError, jwt.PyJWTError) as e:
            print(f'keys: could not be fetched ({type(e).__name__})', flush=True)
            wait = MINUTE
        await asyncio.sleep(wait)
