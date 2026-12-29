"""The private folder: small JSON files that are always replaced as a whole, small pictures, the log of what was sent, and what the
owner changed in drafts. All of it mode 600. Also the paths of the files the owner writes, which are only read here."""
import collections
import json
import os
import tempfile
import time


def save(path, data):
    """The file holds either the old content or the new, never half of one. Bytes are written as is, anything else as JSON."""
    fd, new = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.new-')
    try:
        with os.fdopen(fd, 'wb') as file:                       # mkstemp makes it mode 600
            file.write(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, indent=1).encode())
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
SMALL_MOST = 100_000                    # bytes of a picture that is worth keeping
AROUND = 120                            # seconds around its time within which Telegram sends a scheduled message
THEIRS = ('rules.json', 'guide.md', 'labels.json')


class Store:
    def __init__(self, folder, config, now=time.time):
        self.folder, self.config, self.now = str(folder), str(config), now
        self.new = not os.path.exists(self.path('state.json'))              # a new server
        self.state = load(self.path('state.json'), {'seen': {}, 'looked': {}})
        self.people = load(self.path('people.json'), {})
        self.lists = {'count': 0, 'promises': [], 'done': {}, 'no_nudge': {}} | load(self.path('lists.json'), {})
        self._counts = load(self.path('counts.json'), {})
        self._labels, self._labels_at = {}, None
        self._numbers, self._planned = {}, {}   # what ours() looks at: {chat: numbers}, {chat: {(batch, n): (texts, when)}}
        self._sent = self._read_log()
        self.edits = collections.deque(self._lines('edits.jsonl'), 10)      # the last texts the owner changed in a form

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

    def new_since(self, version):
        """When what this version brought first ran here. 0 on a new server, because there nothing is new to anybody."""
        known = self.state.setdefault('news', {})
        if version not in known:
            known[version] = 0 if self.new else round(self.now())
            save(self.path('state.json'), self.state)
        return known[version]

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

    # the owner's packs as Telegram last listed them, and a small picture of each sticker and GIF: all that a search needs
    def packs(self):
        """[{"id", "hash", "short", "stickers": [[number, emoji], ...]}, ...] in the owner's order."""
        return load(self.path('packs.json'), [])

    def keep_packs(self, packs):
        save(self.path('packs.json'), packs)

    def small(self, number):
        try:
            with open(self.path(f'small/{number}'), 'rb') as file:
                return file.read()
        except FileNotFoundError:
            return None

    def keep_small(self, number, picture):
        if len(picture) <= SMALL_MOST:
            os.makedirs(self.path('small'), 0o700, exist_ok=True)
            save(self.path(f'small/{number}'), picture)

    # a few lines per person, and one note on how the owner writes (key "style")
    def note(self, key, name, text):
        if text:
            self.people[str(key)] = {'name': name, 'note': text, 'at': round(self.now())}
        else:
            self.people.pop(str(key), None)
        save(self.path('people.json'), self.people)

    def note_on(self, key):
        return self.people.get(str(key), {}).get('note', '')

    # what the owner promised, the chats they are done with, and who should not be nudged
    def _keep_lists(self):
        save(self.path('lists.json'), self.lists)

    def promise(self, chat_id, to, what, due):
        """Adds it, with a number of its own. The same promise to the same chat again just gets the new date."""
        found = next((p for p in self.lists['promises'] if p['chat'] == chat_id and p['what'].casefold() == what.casefold()), None)
        if found is None:
            self.lists['count'] += 1
            found = {'n': self.lists['count'], 'chat': chat_id, 'what': what, 'at': round(self.now())}
            self.lists['promises'].append(found)
        found |= {'to': to, 'due': due}
        self._keep_lists()
        return found

    def promised(self, n):
        return next((p for p in self.lists['promises'] if p['n'] == n), None)

    def promise_done(self, n):
        self.lists['promises'].remove(self.promised(n))
        self._keep_lists()

    def mark(self, which, chat_id, value):
        """Puts a chat on the list "done" (with its newest message at that time) or "no_nudge" (with its name). None takes it
        off."""
        self.lists[which].pop(str(chat_id), None)
        if value is not None:
            self.lists[which][str(chat_id)] = value
        self._keep_lists()

    def is_done(self, chat):
        """Whether the owner is done with a chat as it is now. A newer message ends that."""
        return chat.top <= self.lists['done'].get(str(chat.id), -1)

    def no_nudge(self, chat):
        return str(chat.id) in self.lists['no_nudge']

    # how many messages a chat has: asked once, and good until somebody writes there again
    def counted(self, chat):
        """(how many messages it has, how many of the last hundred are the owner's), or None."""
        top, *found = self._counts.get(str(chat.id), (None,))
        return tuple(found) if top == chat.top else None

    def keep_count(self, chat, *found):
        self._counts[str(chat.id)] = [chat.top, *found]
        save(self.path('counts.json'), self._counts)

    # files that only grow, one entry per line
    def _lines(self, name):
        try:
            with open(self.path(name), encoding='utf-8') as file:
                for line in file:
                    try:
                        entry = json.loads(line)
                    except ValueError:                          # half a line, from an interrupted write
                        continue
                    yield entry
        except FileNotFoundError:
            pass

    def _append(self, name, entry):
        fd = os.open(self.path(name), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as file:
            file.write(json.dumps(entry, ensure_ascii=False) + '\n')
            file.flush()
            os.fsync(file.fileno())

    def edited(self, **entry):
        """The owner changed a text in the form: what it was, and what they made of it."""
        entry = {'t': round(self.now()), **entry}
        self._append('edits.jsonl', entry)
        self.edits.append(entry)

    # the log: one line for each step of a message, so an interruption shows
    def _read_log(self):
        out = {}
        for entry in self._lines('sent.jsonl'):
            key = entry['batch'], entry['n']
            out[key] = out.get(key, {}) | entry
        for key, entry in out.items():
            self._remember(key, entry)
        return {key: entry for key, entry in out.items() if self._is_recent(entry)}

    def _is_recent(self, entry):
        """Whether to keep an entry in memory: neither it nor the time its message is scheduled for is long past."""
        return max(entry['t'], entry.get('at', 0)) >= self.now() - KEPT

    def log(self, **entry):
        entry = {'t': round(self.now(), 1), **entry}
        self._append('sent.jsonl', entry)
        key = entry['batch'], entry['n']
        self._sent[key] = self._sent.get(key, {}) | entry
        self._remember(key, self._sent[key])
        for old in [k for k, e in self._sent.items() if not self._is_recent(e)]:
            del self._sent[old]

    def logged(self, hours=24):
        """The last state of every message from the last hours, oldest first: {(batch, n): entry}. A scheduled one is included
        again once its time has come."""
        now, since = self.now(), self.now() - hours * 3600
        return {key: e for key, e in self._sent.items() if e['t'] >= since or since <= e.get('at', 0) <= now}

    def waiting(self):
        """The scheduled messages that Telegram has not sent yet, the next one first."""
        found = [(key, e) for key, e in self._sent.items() if e.get('state') == 'scheduled' and e['at'] > self.now()]
        return dict(sorted(found, key=lambda x: x[1]['at']))

    def _remember(self, key, entry):
        chat, what = entry.get('chat'), entry.get('what')
        if numbers := entry.get('ids') or [n for n in (entry.get('id'),) if n]:         # `id`: up to version 1.0
            self._numbers.setdefault(chat, set()).update(numbers)
        if 'later' in entry:
            texts = ('',) if what in ('sticker', 'gif') else (entry.get('text', ''), *([''] if what == 'files' else []))
            self._planned.setdefault(chat, {})[key] = texts, entry['at']

    def ours(self, chat_id, m):
        """Whether one of the owner's messages was sent from here. A scheduled one gets a new number when Telegram sends it, so
        it is recognized by its text and its time."""
        return m.id in self._numbers.get(chat_id, ()) or any(
            (m.message or '') in texts and (m.from_scheduled or abs(m.date.timestamp() - at) < AROUND)
            for texts, at in self._planned.get(chat_id, {}).values())
