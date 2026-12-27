"""A separate container for opening files that strangers sent.

A photo, video, or voice message can be crafted to attack the program that opens it, so nothing is opened next to the
account's login. The server passes the bytes over a socket to a worker that has no network, no login, and no personal files.
There every file is opened by a process of its own, with a time and memory limit. The two workers: media.py makes images,
speech.py makes transcripts.

The format on the socket and on that process's pipes, both ways: one line of JSON (with "size", the number of bytes that
follow), then the bytes.
"""
import asyncio
import json
import os
import re
import sys

MOST = 64_000_000                       # most bytes accepted


class Failed(Exception):
    """Why there is no answer, in words the reader can act on."""


def packed(head, body):
    return json.dumps({**head, 'size': len(body)}).encode() + b'\n' + body


# the server's side

async def ask(socket, head, blobs, seconds, most, sorry):
    """What the worker makes of these files: (its JSON line, the bytes after it, at most `most`). It opens hostile files, so its
    answers are not trusted either."""
    head = {**head, 'sizes': [len(b) for b in blobs], 'size': sum(map(len, blobs))}
    try:
        async with asyncio.timeout(seconds):
            reader, writer = await asyncio.open_unix_connection(socket, limit=1 << 16)
            try:
                writer.write(json.dumps(head).encode() + b'\n')
                for blob in blobs:
                    writer.write(blob)
                    await writer.drain()
                back = json.loads(await reader.readline())
                if back.get('error'):
                    raise Failed(re.sub('[^ -~]', '', str(back['error']))[:100])
                if not 0 <= back['size'] <= most:
                    raise ValueError('size')
                return back, await reader.readexactly(back['size'])
            finally:
                writer.close()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, asyncio.IncompleteReadError, TimeoutError) as e:
        raise Failed(f'{sorry} ({type(e).__name__})') from None


# the worker's side

async def serve(socket, work, name, at_once, seconds, sorry):
    """Answers each request with what `work(line, bytes, gone)` returns; gone() tells whether the caller has left."""
    gate = asyncio.Semaphore(at_once)

    async def one(reader, writer):
        try:
            async with gate, asyncio.timeout(seconds):
                head = await reader.readline()
                total = json.loads(head)['size']
                if not 0 < total <= MOST:
                    raise Failed('the file is empty or too large')
                answer = await work(head, await reader.readexactly(total), reader.at_eof)
        except Exception as e:                                  # whatever a file or caller does, the next one still gets served
            why = str(e) if isinstance(e, Failed) else f'{sorry} ({type(e).__name__})'
            answer = json.dumps({'error': why}).encode() + b'\n'
        try:
            writer.write(answer)
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    os.umask(0o007)                                             # only the server's group may connect
    server = await asyncio.start_unix_server(one, socket, limit=1 << 16)
    print(f'{name}: ready', flush=True)
    async with server:
        await server.serve_forever()


async def child(command, data, seconds):
    """What a separate process (python -m ghostwriter <command>) makes of this."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, '-m', 'ghostwriter', command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL)
    try:
        async with asyncio.timeout(seconds):
            out, _ = await process.communicate(data)
    except TimeoutError:
        raise Failed('it took too long to open') from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0 or not out:
        raise Failed('the file could not be opened')
    return out


# inside that process: limited() comes before anything is opened

def limited(memory, seconds):
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def taken_in():
    """The request: its JSON line and the files that came with it."""
    head = json.loads(sys.stdin.buffer.readline())
    body, files, at = sys.stdin.buffer.read(head['size']), [], 0
    for n in head['sizes']:
        files.append(body[at:at + n])
        at += n
    return head, files


def give_back(head, body):
    sys.stdout.buffer.write(packed(head, body))
    sys.stdout.buffer.flush()
