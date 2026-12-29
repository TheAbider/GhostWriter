"""ghostwriter <command>, inside the server's container: docker compose exec server ghostwriter <command>

  login           sign in to your account: asks for the app's api_id and api_hash, your phone number, and the code
  logout          end that login at Telegram and delete the file
  stdio           the MCP server on standard input and output, for a client on this computer or over SSH
  prove           use every way of reading once and show that Telegram noticed nothing
  call TOOL JSON  run one of the reading tools and print the answer: call inbox '{"limit": 5}'
  hear < FILE     transcribe an audio file, to test the speech worker
  table           Telegram's own number for each of your stickers and saved GIFs, for labels.json
  health          exits with 0 while the server is healthy (Docker's health check)

What the containers run themselves:

  serve           the server
  media, speech   the two workers: images, and transcripts of voice messages and videos
  get-model       download the speech model and verify every file
  keys            keep Cloudflare's public keys up to date, for remote access
  open-one, sound-of    child processes of the workers
"""
import asyncio
import contextlib
import functools
import importlib
import inspect
import json
import os
import signal
import socket
import sys
import threading
import urllib.error
import urllib.request

from . import paths

# where each command lives, loaded only when needed: the health check and the workers' child processes start often
ELSEWHERE = {'login': 'login.login', 'logout': 'login.logout', 'prove': 'extras.prove', 'table': 'extras.table',
             'serve': 'server.serve', 'media': 'media.serve', 'speech': 'speech.serve', 'keys': 'keys.keep',
             'get-model': 'speech.get_model', 'open-one': 'media.open_one', 'sound-of': 'speech.sound_of'}


def stdio():
    """Connects standard input and output to the running server's own socket (doors.py) until one side is done."""
    door = socket.socket(socket.AF_UNIX)
    try:
        door.connect(paths.DIRECT)
    except OSError:
        sys.exit('the server is not running in this container')

    def there():
        with contextlib.suppress(OSError):
            while some := os.read(0, 1 << 16):
                door.sendall(some)
            door.shutdown(socket.SHUT_WR)
    threading.Thread(target=there, daemon=True).start()
    with contextlib.suppress(OSError):
        while some := door.recv(1 << 16):
            sys.stdout.buffer.write(some)
            sys.stdout.buffer.flush()


def ask_local(path, data=None):
    """(whether it worked, the answer)."""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{paths.LOCAL_PORT}{path}', data=data, timeout=230) as found:
            return True, json.load(found)
    except urllib.error.HTTPError as e:
        return False, json.load(e)
    except OSError as e:
        sys.exit(f'the server does not answer ({e})')


def call(name, args='{}'):
    _, found = ask_local('/call', json.dumps({'tool': name, 'args': json.loads(args)}).encode())
    if 'error' in found:
        sys.exit(found['error'])
    for n, part in enumerate(found.get('content', [])):
        if part['type'] == 'text':
            print(part['text'])
        else:                                                   # an image: its bytes would only fill the screen
            print(f'(image {n}, {len(part["data"]) * 3 // 4} bytes)' if '--pictures' not in sys.argv
                  else f'data:{part["mimeType"]};base64,{part["data"]}')
    sys.exit(1 if found.get('isError') else 0)


def health():
    well, found = ask_local('/healthz')
    print(found['telegram'])
    sys.exit(0 if well else 1)


def hear():
    from . import speech, worker
    try:
        print(asyncio.run(speech.ask(sys.stdin.buffer.read())))
    except worker.Failed as e:
        sys.exit(str(e))


async def waiting(run):
    """For the commands that do nothing most of the time. The loop has to get the stop signal itself: a plain handler misses one
    that arrives just before the loop goes to sleep."""
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, sys.exit)
    await run()


def main():
    command, rest = (sys.argv[1] if len(sys.argv) > 1 else ''), [a for a in sys.argv[2:] if a != '--pictures']
    if command == 'call' and len(rest) in (1, 2):
        return call(*rest)
    if rest or command not in {*ELSEWHERE, 'stdio', 'health', 'hear'}:
        sys.exit(__doc__)
    if command in ELSEWHERE:
        module, name = ELSEWHERE[command].split('.')
        run = getattr(importlib.import_module(f'ghostwriter.{module}'), name)
    else:
        run = {'stdio': stdio, 'health': health, 'hear': hear}[command]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())        # without it a container's first process ignores the stop signal
    if command in ('media', 'speech', 'keys'):
        run = functools.partial(waiting, run)
    try:
        asyncio.run(run()) if inspect.iscoroutinefunction(run) else run()
    except (KeyboardInterrupt, EOFError):
        sys.exit('\nStopped.')


if __name__ == '__main__':
    main()
