"""The private folder: small JSON files that are always replaced as a whole, and the log of what was sent. All of it mode 600.
Also the paths of the files the owner writes, which are only read here."""
import json
import os
import tempfile
import time


def save(path, data):
    """The file holds either the old content or the new, never half of one."""
    fd, new = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.new-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:      # mkstemp makes it mode 600
            json.dump(data, file, ensure_ascii=False, indent=1)
            file.flush()
            os.fsync(file.fileno())
        os.replace(new, path)
    except BaseException:
        os.unlink(new)
        raise


def load(path, empty):
    """The file's content, or `empty` if there is no file. An unreadable file is an error: it is never overwritten."""
    try:
        with open(path, encoding='utf-8') as file:
            return json.load(file)
    except FileNotFoundError:
        return empty


KEPT = 8 * 24 * 3600                    # seconds of the log to keep in memory; the file keeps all of it
THEIRS = ('rules.json', 'guide.md', 'labels.json')


class Store:
    def __init__(self, folder, config, now=time.time):
        self.folder, self.config, self.now = str(folder), str(config), now
        self.state = load(self.path('state.json'), {'seen': {}, 'looked': {}})
        self.people = load(self.path('people.json'), {})
        self._labels, self._labels_at = {}, None
        self._sent = self._read_log()

    def path(self, name):
        return os.path.join(self.config if name in THEIRS else self.folder, name)

    # what was read here, and up to which message
    def saw(self, chat_id, low, top, whole=False):
        """The newest messages of a chat were shown, from `low` to `top` without a gap (`whole`: there is nothing older)."""
        old_top, _, old_low = self.seen(chat_id) or (0, 0, 0)
        if old_top and low <= old_top:                          # it connects to what was shown before
            low = min(low, old_low)
        self._saw(chat_id, max(top, old_top), 0 if whole else low)

    def saw_older(self, chat_id, before, low, whole=False):
        """An older page was shown: the messages before `before`, down to `low`. It counts if it connects to the newer ones."""
        top, _, old_low = self.seen(chat_id) or (0, 0, 0)
        if top and before >= old_low:
            self._saw(chat_id, top, 0 if whole else min(low, old_low))

    def _saw(self, chat_id, top, low):
        self.state['seen'][str(chat_id)] = [top, self.now(), low]
        save(self.path('state.json'), self.state)

    def seen(self, chat_id):
        """(the newest message read here, when, the oldest one with nothing skipped in between), or None."""
        found = self.state['seen'].get(str(chat_id))
        return tuple(found) if found else None

    def rest(self, until):
        """Telegram limited the account: nothing is sent before this time."""
        self.state['rest_until'] = max(until, self.state.get('rest_until', 0))
        save(self.path('state.json'), self.state)

    # stickers and GIFs by Telegram's own number, because their place in a pack changes when the pack does
    def labels(self):
        """The owner's labels: {number: what it shows}, '' for one that is never sent. Reloaded when the file changes."""
        path = self.path('labels.json')
        try:
            at = os.stat(path).st_mtime_ns
        except FileNotFoundError:
            return {}
        if at != self._labels_at:
            self._labels, self._labels_at = load(path, {}), at
        return self._labels

    def looked(self, numbers):
        old = self.now() - 7 * 86400
        kept = {n: t for n, t in self.state['looked'].items() if t > old}
        self.state['looked'] = kept | {n: self.now() for n in numbers}
        save(self.path('state.json'), self.state)

    def has_looked(self, number):
        return self.state['looked'].get(number, 0) > self.now() - 7 * 86400

    # a few lines per person, and one note on how the owner writes (key "style")
    def note(self, key, name, text):
        if text:
            self.people[str(key)] = {'name': name, 'note': text, 'at': round(self.now())}
        else:
            self.people.pop(str(key), None)
        save(self.path('people.json'), self.people)

    def note_on(self, key):
        return self.people.get(str(key), {}).get('note', '')

    # the log: one line for each step of a message, so an interruption shows
    def _read_log(self):
        since, out = self.now() - KEPT, {}
        try:
            with open(self.path('sent.jsonl'), encoding='utf-8') as file:
                for line in file:
                    try:
                        entry = json.loads(line)
                    except ValueError:                          # half a line, from an interrupted write
                        continue
                    if entry['t'] >= since:
                        key = entry['batch'], entry['n']
                        out[key] = out.get(key, {}) | entry
        except FileNotFoundError:
            pass
        return out

    def log(self, **entry):
        entry = {'t': round(self.now(), 1), **entry}
        fd = os.open(self.path('sent.jsonl'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as file:
            file.write(json.dumps(entry, ensure_ascii=False) + '\n')
            file.flush()
            os.fsync(file.fileno())
        key = entry['batch'], entry['n']
        self._sent[key] = self._sent.get(key, {}) | entry
        while (oldest := next(iter(self._sent)))[0] != entry['batch'] and self._sent[oldest]['t'] < self.now() - KEPT:
            del self._sent[oldest]

    def logged(self, hours=24):
        """The last state of every message from the last hours, oldest first: {(batch, n): entry}."""
        since = self.now() - hours * 3600
        return {key: entry for key, entry in self._sent.items() if entry['t'] >= since}
