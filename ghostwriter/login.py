"""The account's login: one file, created and ended by the owner at their own keyboard, and readable by nobody else."""
import contextlib
import getpass
import json
import os
import re
import shutil
import sys

from telethon import errors, functions as f

from . import __version__
from .guard import Client
from .paths import APP, SESSION

DEVICE = os.environ.get('GHOSTWRITER_DEVICE') or 'GhostWriter'  # the name of this login in Telegram's list of devices


def client(session, app, signing=False):
    out = Client(session, app['id'], app['hash'], device_model=DEVICE, system_version='Linux', app_version=__version__,
                 receive_updates=signing, flood_sleep_threshold=60, connection_retries=3 if signing else -1, retry_delay=5)
    out.signing = signing
    out.parse_mode = None
    return out


def stored():
    with open(APP, encoding='utf-8') as file:
        return json.load(file)


@contextlib.asynccontextmanager
async def borrowed(name, signing=False):
    """A connection that uses a temporary copy of the login, because the server has the file itself open."""
    os.umask(0o077)
    copy = f'{SESSION[:-8]}-{name}.session'
    shutil.copy(SESSION, copy)
    tg = client(copy, stored(), signing)
    try:
        await tg.connect()
        yield tg
    finally:
        await tg.disconnect()
        for left in (copy, f'{copy}-journal'):
            if os.path.exists(left):
                os.unlink(left)


async def valid(tg):
    """Whether Telegram still accepts this login. (The library's own check takes every refusal for a no, even a short hiccup.)"""
    try:
        await tg(f.updates.GetStateRequest())
    except (errors.UnauthorizedError, errors.AuthKeyError):
        return False
    return True


def which_login():
    """The number of the login file on disk: a new login is a new file. None without one."""
    try:
        return os.stat(SESSION).st_ino
    except FileNotFoundError:
        return None


# signing in and out

async def still_valid():
    """Whether Telegram still accepts the login on this server (it can be ended from the phone)."""
    try:
        async with borrowed('look', signing=True) as tg:
            return await valid(tg)
    except ConnectionError:
        sys.exit('Telegram can\'t be reached from this server. Nothing was changed.')


async def login():
    if not sys.stdin.isatty():
        sys.exit('login needs an interactive terminal: docker compose exec server ghostwriter login')
    os.umask(0o077)
    if os.path.exists(SESSION) and await still_valid():
        sys.exit('An account is already signed in. To switch, run "ghostwriter logout" first.')
    print('\nThis signs the server in to your Telegram account. What you type stays in the server\'s private folder.\n'
          'The first two values are at https://my.telegram.org under "API development tools".\n')
    while True:
        number = input('App api_id: ').strip()
        if number.isascii() and number.isdigit():
            break
        print('  That should be a number. Look for "App api_id".')
    while True:
        secret = getpass.getpass('App api_hash (stays hidden while you paste it): ').strip().lower()
        if re.fullmatch(r'[0-9a-f]{32}', secret):
            break
        print('  That doesn\'t look right: it has exactly 32 letters and digits.')
    app, new = {'id': int(number), 'hash': secret}, f'{SESSION[:-8]}-new.session'
    if os.path.exists(new):
        os.unlink(new)
    tg, closed = client(new, app, signing=True), False
    try:
        await tg.connect()
        phone = input('Phone number with country code (like +1...), or press Enter for a QR code: ').strip()
        try:
            if phone:
                kind = type((await tg.send_code_request(phone)).type).__name__.removeprefix('SentCodeType')
                print('Telegram sent a code ' + {
                    'App': 'to your Telegram app (the chat called "Telegram").', 'Sms': 'by text message.',
                    'EmailCode': 'to your email address.'}.get(kind, f'({kind}).'))
                await thrice('Code (stays hidden): ', 'That code is wrong. Try again.', errors.PhoneCodeInvalidError,
                             lambda text: tg.sign_in(phone, text.strip()))
            else:
                await by_qr(tg)
        except errors.SessionPasswordNeededError:
            await thrice('Two-step verification password (stays hidden): ', 'That password is wrong. Try again.',
                         errors.PasswordHashInvalidError, lambda text: tg.sign_in(password=text))
        me = await tg.get_me()
        await tg.disconnect()
        closed = True                                           # disconnecting a second time would create a new, empty file
        with open(os.open(APP, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as file:
            os.chmod(file.fileno(), 0o600)                      # also if it was there before
            json.dump(app, file)
        os.chmod(new, 0o600)
        os.replace(new, SESSION)
        print(f'\nDone! Signed in as {me.first_name}. Telegram will tell you about a new login called "{DEVICE}": that is '
              'this server.\nYou can end it any time on your phone under Settings > Devices.')
    except errors.RPCError as e:
        sys.exit(f'\nTelegram refused: {type(e).__name__.removesuffix("Error")}. Nothing was saved. Run the same command again.')
    except ConnectionError:
        sys.exit('\nTelegram can\'t be reached from this server. Nothing was saved.')
    finally:
        if not closed:
            await tg.disconnect()
        for left in (new, f'{new}-journal'):
            if os.path.exists(left):
                os.unlink(left)


async def thrice(question, again, wrong, use):
    for left in (2, 1, 0):
        while not (text := getpass.getpass(question)).strip():  # just Enter: the library would take it as "send me a new code"
            pass
        try:
            return await use(text)
        except wrong:
            if not left:
                raise
            print(f'  {again}')


async def by_qr(tg):
    import qrcode
    waiting = await tg.qr_login()
    for _ in range(6):
        picture = qrcode.QRCode(border=2)
        picture.add_data(waiting.url)
        picture.print_ascii(invert=True)
        print('On your phone: open Telegram > Settings > Devices > Link Desktop Device and scan this code.')
        try:
            return await waiting.wait(25)
        except TimeoutError:
            await waiting.recreate()
    raise SystemExit('Nobody scanned the code. Run the same command again.')


async def logout():
    if not os.path.exists(SESSION):
        sys.exit('Nobody is signed in.')
    if input('End the login on this server? Type yes: ').strip().lower() != 'yes':
        sys.exit('Nothing was changed.')
    try:
        async with borrowed('out', signing=True) as tg:
            if await valid(tg) and not await tg.log_out():
                sys.exit('Telegram did not accept it. Nothing was changed. End the login on your phone (Settings > Devices).')
    except ConnectionError:
        sys.exit('Telegram can\'t be reached. Nothing was changed. End the login on your phone (Settings > Devices).')
    os.unlink(SESSION)
    print('Signed out. The server is waiting for a new login.')
