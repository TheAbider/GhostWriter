"""The server: the account while somebody is signed in, the tools, and the ways to reach them."""
import asyncio
import contextlib
import logging
import os
import signal
import time

import uvicorn

from . import __version__, doors, guard, login, news, paths
from .account import Account
from .app import Hub, build
from .outbox import Outbox
from .store import Store


class Quiet(logging.Handler):
    """Library log messages without the values in them, since those could quote a chat: only where it happened and the kind of
    error. Of the less important ones only the pauses Telegram asked for: how long, and for which request."""
    def emit(self, record):
        if record.levelno < logging.WARNING:
            if 'flood wait' in str(record.msg):
                print(f'telegram: asked for a pause of {record.args[1]} s ({guard.asking.get()})', flush=True)
            return
        kind = f' ({record.exc_info[0].__name__})' if record.exc_info and record.exc_info[0] else ''
        text = str(record.msg).split('\n')[0][:150] if record.args else ''      # with separate arguments this is only a template
        print(f'{record.levelname.lower()} {record.name}:{record.lineno} {text}{kind}', flush=True)


async def serve():
    logging.basicConfig(level=logging.WARNING, handlers=[Quiet()], force=True)
    logging.getLogger('telethon.client.users').setLevel(logging.INFO)       # for the pauses Telegram asks for
    os.umask(0o077)
    store = Store(paths.PRIVATE, paths.CONFIG)
    for version in news.NEWS:
        store.new_since(version)
    hub, state = Hub(None, store, None), {'text': 'starting', 'well': True, 'at': 0.0, 'since': time.monotonic()}

    async def prepare(account):
        """Once a day, slowly: fetches the small pictures of new stickers, and counts the messages in chats that went quiet."""
        while True:
            await asyncio.sleep(60)
            try:
                came, failed = await account.prepare()
                if came or failed:
                    print(f'stickers: fetched {came} small pictures' + (f', {failed} failed' if failed else ''), flush=True)
                await account.gone_quiet(30, patience=600)
            except Exception as e:
                print(f'the daily work was not finished ({type(e).__name__})', flush=True)
            await asyncio.sleep(24 * 3600)

    async def let_go(why):
        account, outbox, hub.account, hub.outbox = hub.account, hub.outbox, None, None
        if 'preparing' in state:
            state.pop('preparing').cancel()
        if outbox is not None:
            outbox.stop(why)
            await outbox.idle(15, list(outbox.batches.values()))
            outbox.end()
        if account is not None:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(10):
                    await account.client.disconnect()

    def tell(text, well):
        state.update(text=text, well=well, since=time.monotonic())
        hub.why_no_account = f'Telegram is not available right now: {text}'

    async def connect():
        tg = login.client(paths.SESSION, login.stored())
        os.chmod(paths.SESSION, 0o600)
        try:
            await tg.connect()
            if not await login.valid(tg):
                await tg.disconnect()
                tell('the login is no longer valid: sign in again', False)
                return print('telegram: the login is no longer valid', flush=True)
            account = Account(tg, store)
            account.rules = hub.rules()
            await account.start()
        except BaseException:                                   # never two connections with the same login file
            await tg.disconnect()
            raise
        hub.account, hub.outbox = account, Outbox(account, store, hub.rules)
        state.update(text='signed in', well=True, at=time.monotonic(), preparing=asyncio.create_task(prepare(account)))
        print('telegram: signed in', flush=True)

    async def follow():
        """Watches the login file come and go (ghostwriter login and logout run alongside this process), and reconnects when a
        message is stuck in the old connection."""
        have = 0
        while True:
            try:
                now, broken = login.which_login(), hub.account is not None and hub.account.broken
                if now != have or broken:
                    await let_go('the connection was lost before it was sent' if broken else 'the login was changed before it was sent')
                    tell('nobody has signed in yet', True)
                    have = now
                    if now is not None:
                        tell('starting', True)
                        await connect()
            except Exception as e:                              # try again later: it may be the network
                tell(f'startup failed ({type(e).__name__})', False)
                print(f'telegram: startup failed ({type(e).__name__})', flush=True)
                have = 0
                await asyncio.sleep(60)
            await asyncio.sleep(3)

    async def look():
        """Checks with Telegram itself at most once every five minutes."""
        if state['text'] == 'starting' and time.monotonic() - state['since'] > 180:
            return False, 'Telegram has not answered since startup'
        if hub.account is not None and time.monotonic() - state['at'] > 300:
            state['at'] = time.monotonic()
            try:
                async with asyncio.timeout(20):
                    if await hub.account.client.get_me() is None:
                        state.update(text='the login is no longer valid: sign in again', well=False)
                    else:
                        state.update(text='signed in', well=True)
            except Exception as e:
                state.update(text=f'Telegram does not answer ({type(e).__name__})', well=False)
        return state['well'], state['text']

    class Web(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self):                              # two servers in one process: shutting down is up to us
            yield

    server = build(hub)
    webs = [(doors.Local(server, look), '127.0.0.1', paths.LOCAL_PORT, 'off')]
    if os.environ.get('GHOSTWRITER_FRONT'):
        host, _, port = os.environ['GHOSTWRITER_FRONT'].rpartition(':')
        webs.append((doors.front(server, *(os.environ.get(f'GHOSTWRITER_{k}', '') for k in ('HOST', 'TEAM', 'APP', 'OWNER', 'KEYS'))),
                     host, int(port), 'on'))
    runs = [Web(uvicorn.Config(app, host=host, port=port, log_level='warning', access_log=False, log_config=None,
                               server_header=False, lifespan=lifespan, timeout_graceful_shutdown=5))
            for app, host, port, lifespan in webs]
    direct = await doors.direct(server, paths.DIRECT)
    stop = asyncio.Event()
    for sign in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sign, stop.set)
    print(f'ghostwriter {__version__}: up' + ', remote access on' * (len(webs) > 1), flush=True)
    following, stopping = asyncio.create_task(follow()), asyncio.create_task(stop.wait())
    serving = asyncio.gather(*(r.serve() for r in runs))
    await asyncio.wait({serving, stopping}, return_when=asyncio.FIRST_COMPLETED)
    following.cancel()
    direct.close()
    for r in runs:
        r.should_exit = True
    await let_go('the server was stopped before it was sent')
    direct.close_clients()
    await serving
    print('ghostwriter: down', flush=True)
