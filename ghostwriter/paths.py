"""Where things are in the containers. Nothing is imported here, so the small commands start right away."""
import os

PRIVATE = os.environ.get('GHOSTWRITER_PRIVATE', '/data/private')    # login, notes, and log: written by the server
CONFIG = os.environ.get('GHOSTWRITER_CONFIG', '/data/config')       # rules.json, guide.md, labels.json: written by the owner
SESSION, APP = f'{PRIVATE}/account.session', f'{PRIVATE}/app.json'
DIRECT = f'{PRIVATE}/direct.sock'                                   # for clients on this computer (doors.py)
LOCAL_PORT = int(os.environ.get('GHOSTWRITER_LOCAL_PORT', 8770))    # on the container's own 127.0.0.1
MEDIA = os.environ.get('GHOSTWRITER_MEDIA', '/run/media/media.sock')
SPEECH = os.environ.get('GHOSTWRITER_SPEECH', '/run/speech/speech.sock')
MODEL = os.environ.get('GHOSTWRITER_MODEL', '/model')
KEYS = '/run/keys/keys.json'                                        # Cloudflare's public keys, for remote access (keys.py)
