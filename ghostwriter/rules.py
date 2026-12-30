"""The owner's own rules, from the files they write themselves (paths.CONFIG).

rules.json (every key is optional except `never`):
  never     chats that are never messaged: [{"id": 123}, {"name": "somebody"}]. A name matches the @username, the display
            name, or a whole word of either, ignoring case. These chats can still be read. "quiet": true turns off the
            warning about a name that matches no chat, for one that may show up some day
  hide      chats that are not shown at all, written the same way
  refuse    text that never belongs in the owner's messages, like a long dash: a message with it is refused
  stickers  "labeled" (the default): only stickers and GIFs described in labels.json can be sent; "all": the others too
  limits    see LIMITS
  timezone  for the times shown and the times asked for, like "Europe/Berlin" (default: UTC)
  about     a comment for the owner; nothing reads it

Without a valid rules.json nothing is shown or sent at all: a typo must never open the door.
"""
import datetime
import json
import re
import zoneinfo

LIMITS = {
    'batch': 60,                # messages in one batch
    'day': 1000,                # messages in 24 hours
    'first_day': 10,            # first messages to people there is no chat with yet, in 24 hours
    'same_text': 5,             # chats that can get the same text (over 20 characters), in 24 hours
    'links_day': 10,            # messages with a link, in 24 hours
    'read_hours': 12,           # after this many hours a chat with new messages has to be read again before it can be answered
}
# Telegram's own accounts: login codes arrive there, so they can't be read through this server
SERVICE = frozenset((777000, 42777, 489000))


class BadRules(Exception):
    pass


class BadTime(Exception):
    """A time that can't be read, in words the reader can act on."""


def words(text):
    return re.findall(r'\w+', text.casefold())


class Rules:
    def __init__(self, data):
        if not isinstance(data, dict) or not isinstance(data.get('never'), list):
            raise BadRules('"never" must be a list')
        unknown = set(data) - {'never', 'hide', 'refuse', 'stickers', 'limits', 'timezone', 'about'}
        if unknown:
            raise BadRules(f'unknown keys: {", ".join(sorted(unknown))}')
        self.never, self.hide = self._people(data['never']), self._people(data.get('hide', []))
        limits = data.get('limits', {})
        if not isinstance(limits, dict) or set(limits) - set(LIMITS) \
                or not all(type(v) is int and v >= 0 for v in limits.values()):
            raise BadRules(f'"limits" takes whole numbers for {", ".join(LIMITS)}')
        self.limits = LIMITS | limits
        refuse = data.get('refuse', [])
        if not isinstance(refuse, list) or not all(isinstance(r, str) and r for r in refuse):
            raise BadRules('"refuse" must be a list of texts')
        self.refuse = tuple(refuse)
        if data.get('stickers', 'labeled') not in ('labeled', 'all'):
            raise BadRules('"stickers" must be "labeled" or "all"')
        self.any_sticker = data.get('stickers') == 'all'
        try:
            self.tz = zoneinfo.ZoneInfo(data.get('timezone', 'UTC'))
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, TypeError) as e:
            raise BadRules(f'unknown timezone: {data.get("timezone")!r}') from e

    @staticmethod
    def _people(entries):
        if not isinstance(entries, list):
            raise BadRules('"hide" must be a list')
        for e in entries:
            if not isinstance(e, dict) or set(e) - {'quiet'} not in ({'id'}, {'name'}) \
                    or type(e.get('quiet', True)) is not bool \
                    or ('id' in e and type(e['id']) is not int) \
                    or ('name' in e and (not isinstance(e['name'], str) or not words(e['name']))):
                raise BadRules(f'a person is written as {{"id": number}} or {{"name": text}}, not {json.dumps(e)[:80]}')
        return tuple(entries)

    @classmethod
    def load(cls, path):
        try:
            with open(path, encoding='utf-8') as file:
                data = json.load(file)
        except FileNotFoundError:
            raise BadRules('there is no rules.json yet') from None
        except (OSError, ValueError) as e:
            raise BadRules(f'rules.json is not valid ({type(e).__name__})') from None
        return cls(data)

    @staticmethod
    def _matches(entry, chat_id, *names):
        if 'id' in entry:
            return entry['id'] == chat_id
        wanted = words(entry['name'])
        for name in names:
            have = words(name or '')
            if any(have[i:i + len(wanted)] == wanted for i in range(len(have) - len(wanted) + 1)):
                return True
        return False

    def is_never(self, chat_id, *names):
        return any(self._matches(e, chat_id, *names) for e in self.never)

    def is_hidden(self, chat_id, *names):
        return chat_id in SERVICE or any(self._matches(e, chat_id, *names) for e in self.hide)

    def shows(self, labels, number):
        """What a sticker or GIF shows according to labels.json; '' if it has no label and needs none; None if it must not be
        sent. (An empty label means never, whatever `stickers` says.)"""
        said = labels.get(str(number))
        return said or ('' if self.any_sticker and said is None else None)

    def moment(self, text, end=False):
        """A day ("2026-12-24") or a minute ("2026-12-24 18:00") in the owner's timezone. A day by itself means its first moment,
        or with `end` the first moment after it."""
        found = re.fullmatch(r'(\d{4})-(\d\d?)-(\d\d?)(?:[ T]+(\d\d?):(\d\d))?', text.strip())
        try:
            at = datetime.datetime(*(int(x) for x in found.groups() if x), tzinfo=self.tz)
        except (AttributeError, ValueError):
            raise BadTime(f'"{text[:40]}" is not a time like "2026-12-24" or "2026-12-24 18:00"') from None
        return at + datetime.timedelta(days=1) if end and not found[4] else at

    def unmatched(self, chats):
        """The `never` entries that match no chat: a name with a typo protects nobody."""
        return [e for e in self.never if not e.get('quiet') and not any(self._matches(e, c.id, c.name, c.username) for c in chats)]


def why_not(rules, chat, archived=False):
    """Why this chat can't be messaged, or ''. `archived`: the owner asked for exactly this chat, archived or not. That only
    allows an archived chat, nothing else: whoever is on the never list stays on it."""
    if rules is None:
        return 'the rules file can\'t be read, so nothing is sent'
    if rules.is_hidden(chat.id, chat.name, chat.username):
        return 'this chat is not available here'
    if rules.is_never(chat.id, chat.name, chat.username):
        return 'the owner never wants to message this chat'
    if chat.archived and not archived:
        return 'the chat is archived: only if the owner asked for exactly this one, set "archived": true'
    if chat.kind == 'bot':
        return 'this is a bot'
    if chat.kind not in ('person', 'group', 'self'):
        return 'this is a channel, not a conversation'
    if chat.gone:
        return 'this account was deleted'
    return ''
