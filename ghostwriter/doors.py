"""How clients reach the tools (app.py).

  direct   a Unix socket in the private folder, for `ghostwriter stdio`. Only this container's own user can use it, and that
           user can read the login anyway. Everything works here, including the approval form.
  front    HTTP for the owner's client on another device, behind Cloudflare Access. A request only counts with the token
           that Access adds to it: signed by Cloudflare, for this app, not expired, and for the owner's own address.
  local    HTTP on the container's own 127.0.0.1: the health check, and reading (not sending) for `ghostwriter call`.
"""
import asyncio
import base64
import hashlib
import json
import time

import jwt
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.stdio import stdio_server
from mcp.server.transport_security import TransportSecuritySettings

from . import paths
from .app import LOCAL_CALL
from .keys import Keys

LINE_MOST = 4 << 20                     # most bytes in one message from a client on this computer


# direct

class Lines:
    """A connection dressed up as the two text files that the library's stdio expects."""
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    def __aiter__(self):
        return self

    async def __anext__(self):
        if line := await self.reader.readline():
            return line.decode('utf-8', 'replace')
        raise StopAsyncIteration

    async def write(self, text):
        self.writer.write(text.encode())

    async def flush(self):
        await self.writer.drain()


async def direct(server, path):
    """The socket. Every connection is one client with an MCP session of its own, which ends with it."""
    inner = server._lowlevel_server                             # what the library's own run_stdio_async uses

    async def one(reader, writer):
        lines = Lines(reader, writer)
        try:
            async with stdio_server(lines, lines) as (read, write):
                await inner.run(read, write, inner.create_initialization_options())
        except Exception as e:                                  # one client disconnecting must not affect the others
            print(f'direct: a client disconnected ({type(e).__name__})', flush=True)
        finally:
            writer.close()

    return await asyncio.start_unix_server(one, path, limit=LINE_MOST)      # serve() set the umask, so nobody else can use it


# front

def claims_of(headers, keys):
    """What Cloudflare Access says about the caller, or None: from exactly one token, signed with one of its keys. Without
    `keys` the signature check is left to the tunnel, which can do it too ("Protect with Access")."""
    try:
        one, = (value for name, value in headers if name.lower() == b'cf-access-jwt-assertion')
        one = one.decode('ascii')
        if keys is not None:
            key = keys(jwt.get_unverified_header(one).get('kid'))
            return key and jwt.decode(one, key, algorithms=['RS256'], options={     # may() checks the rest
                'verify_exp': False, 'verify_aud': False, 'verify_iss': False, 'verify_iat': False, 'verify_nbf': False})
        _, body, _ = one.split('.')
        return json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
    except (ValueError, jwt.PyJWTError):
        return None


class Front:
    """Only lets the owner's own token through. `owner` is their email address or its SHA-256."""
    def __init__(self, app, team, app_id, owner, keys, now=time.time):
        if not (team and app_id and owner):
            raise ValueError('remote access needs GHOSTWRITER_TEAM, GHOSTWRITER_APP, and GHOSTWRITER_OWNER')
        self.app, self.team, self.app_id, self.keys, self.now = app, team, app_id, keys, now
        self.owner = self.known(owner) if '@' in owner else owner.lower()

    @staticmethod
    def known(email):
        return hashlib.sha256(email.strip().lower().encode()).hexdigest()

    def may(self, claims):
        if not isinstance(claims, dict):
            return False
        audience, end = claims.get('aud'), claims.get('exp')
        return self.app_id in (audience if isinstance(audience, list) else [audience]) \
            and claims.get('iss') == f'https://{self.team}.cloudflareaccess.com' \
            and isinstance(end, (int, float)) and end > self.now() \
            and self.known(str(claims.get('email') or '')) == self.owner

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and not self.may(claims_of(scope['headers'], self.keys)):
            return await answer(send, 403, {'error': 'access denied'})
        if scope['type'] == 'websocket':
            return await send({'type': 'websocket.close', 'code': 1008})
        await self.app(scope, receive, send)


def front(server, host, team, app_id, owner, keys=''):
    """`keys`: the file with Cloudflare's keys, or "tunnel" if only the tunnel checks the signature."""
    if not host:
        raise ValueError('remote access needs GHOSTWRITER_HOST, the hostname clients connect to')
    app = server.streamable_http_app(
        streamable_http_path='/mcp',
        transport_security=TransportSecuritySettings(allowed_hosts=[host], allowed_origins=[f'https://{host}']))
    return Front(app, team, app_id, owner, None if keys == 'tunnel' else Keys(keys or paths.KEYS))


# local

LOCAL = frozenset(('owner_notes', 'inbox', 'wait_for_news', 'left_on_read', 'read_chats', 'search_messages', 'find_chat', 'look',
                   'saved_files', 'stickers', 'saved_gifs', 'send_status', 'stop_sending'))


async def answer(send, status, body, kind=b'application/json'):
    body = body if isinstance(body, bytes) else json.dumps(body).encode()
    await send({'type': 'http.response.start', 'status': status,
                'headers': [(b'content-type', kind), (b'content-length', str(len(body)).encode())]})
    await send({'type': 'http.response.body', 'body': body})


class Local:
    """GET /healthz: 200 while the account answers (or nobody has signed in yet), 503 if it does not. POST /call: the same
    tools for somebody on the server itself, except for the ones that write. What is looked at here does not count as read
    or seen by the client."""
    def __init__(self, server, look):
        self.server, self.look = server, look

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return
        if (scope['method'], scope['path']) == ('GET', '/healthz'):
            well, text = await self.look()
            return await answer(send, 200 if well else 503, {'telegram': text})
        if (scope['method'], scope['path']) != ('POST', '/call'):
            return await answer(send, 404, {'error': 'not found'})
        body, more = b'', True
        while more:
            part = await receive()
            body, more = body + part.get('body', b''), part.get('more_body', False)
        try:
            ask = json.loads(body)
            name, args = ask['tool'], ask.get('args') or {}
        except (ValueError, KeyError, TypeError):
            return await answer(send, 400, {'error': 'send {"tool": name, "args": {}}'})
        if name not in LOCAL:
            return await answer(send, 403, {'error': f'not available here, only: {", ".join(sorted(LOCAL))}'})
        local_call = LOCAL_CALL.set(True)
        try:
            found = await self.server.call_tool(name, args)
        except Exception as e:
            return await answer(send, 200, {'error': str(e) if isinstance(e, ToolError) else type(e).__name__})
        finally:
            LOCAL_CALL.reset(local_call)
        await answer(send, 200, found.model_dump(mode='json', by_alias=True, exclude_none=True))
