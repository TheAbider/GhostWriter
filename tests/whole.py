#!/usr/bin/env python3
"""Tests the containers as Docker runs them, without an account: what checks.py can't see. Stops them at the end.

  docker compose up -d --build --wait && python3 tests/whole.py
"""
import json
import subprocess
import sys


def run(*command, data=None):
    done = subprocess.run(command, input=data, capture_output=True, text=True, timeout=60)
    return done.returncode, (done.stdout + done.stderr).strip()


def inside(container, *command):
    return run('docker', 'exec', '-i', container, *command)


def check(name, good, *seen):
    print('ok  ' if good else 'FAIL', name, *([] if good else map(repr, seen)), flush=True)
    failed.append(name) if not good else None


class Client:
    """A client that speaks the protocol by hand, started the way the README describes."""
    def __init__(self):
        self.process = subprocess.Popen(['docker', 'exec', '-i', 'ghostwriter', 'ghostwriter', 'stdio'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, encoding='utf-8')
        self.number = 0

    def tell(self, method, **params):
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'method': method, 'params': params}) + '\n')
        self.process.stdin.flush()

    def ask(self, method, **params):
        self.number += 1
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.number, 'method': method, 'params': params}) + '\n')
        self.process.stdin.flush()
        while True:
            back = json.loads(self.process.stdout.readline())
            if back.get('id') == self.number:
                return back['result']


PICTURE = '''
import asyncio, io
from PIL import Image
from ghostwriter import media
file = io.BytesIO()
Image.new('RGB', (900, 300), (200, 30, 30)).save(file, 'PNG')
found = Image.open(io.BytesIO(asyncio.run(media.ask('image', [file.getvalue()]))))
print(found.format, found.size, all(abs(a - b) < 9 for a, b in zip(found.getpixel((5, 5)), (200, 30, 30))))
'''
failed = []
code, out = inside('ghostwriter', 'ghostwriter', 'health')
check('the server is healthy and waits for a login', (code, out) == (0, 'nobody has signed in yet'), code, out)
client = Client()
hello = client.ask('initialize', protocolVersion='2025-06-18', capabilities={'elicitation': {}}, clientInfo={'name': 'whole.py', 'version': '1'})
client.tell('notifications/initialized')
check('it introduces itself', hello['serverInfo']['name'] == 'ghostwriter' and 'real Telegram account' in hello['instructions'], hello)
tools = {t['name']: t['annotations'] for t in client.ask('tools/list')['tools']}
sends = {n for n, a in tools.items() if a['destructiveHint']}
check('seventeen tools, and only two of them can send', len(tools) == 17 and sends == {'send_messages', 'show_form_again'}, tools)
found = client.ask('tools/call', name='inbox', arguments={})
check('without a login every tool says so', found['isError'] and 'nobody has signed in yet' in found['content'][0]['text'], found)
client.process.stdin.close()
check('it exits when its client does', client.process.wait(20) == 0)
code, out = inside('ghostwriter', 'python', '-c', PICTURE)
check('an image goes to the worker and comes back', (code, out) == (0, 'JPEG (900, 300) True'), code, out)
for name in ('ghostwriter', 'ghostwriter-media'):
    code, out = inside(name, 'sh', '-c', 'grep -E "^(CapEff|CapBnd|NoNewPrivs):" /proc/1/status | tr -s "\\t\\n" " "; touch /app/x /tmp/x 2>&1; id -u')
    check(f'{name}: no privileges, and read-only except for its volumes', out.startswith('CapEff: 0000000000000000 CapBnd: 0000000000000000 NoNewPrivs: 1')
          and out.count('Read-only file system') == 2 and not out.endswith('\n0'), out)
code, out = inside('ghostwriter-media', 'sh', '-c', 'ls /sys/class/net; ls /data/private 2>&1')
check("the media worker has no network and can't see the private folder", out.startswith('lo\n') and out.endswith('Permission denied'), out)
run('docker', 'compose', 'stop')
code, out = run('docker', 'inspect', '-f', '{{.State.ExitCode}}', 'ghostwriter', 'ghostwriter-media')
check('both stop cleanly', (code, out) == (0, '0\n0') and run('docker', 'logs', 'ghostwriter')[1].endswith('ghostwriter: down'), out)
sys.exit(f'{len(failed)} failed' if failed else 0)
