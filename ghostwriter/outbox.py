"""Sending: a batch of messages is checked, shown to the owner as a form, and then sent slowly.

  examine   checks every message against the owner's rules. One that can't be sent is left out and named, the rest go on
  form      what the client shows the owner: a checkbox per message with its exact text and who gets it, and a field below it to
            change that text
  answered  what the owner checked. A checkbox only counts for exactly what it showed, and a form can be approved only once
  closed    a form without an approval is kept for half an hour, so it can be shown again
  add       puts those messages in the queue; the worker sends them at a human pace
  worker    looks at each chat again right before sending. If the person wrote in the meantime, or the owner did, or the
            message being answered was changed, that message is held back, and the client is shown what came in. A chat is
            marked as read only after its answer was sent, only up to the last message read here, and not at all if it has
            older unread messages that were never shown. A message that broke off while being sent is never sent twice, and
            nothing is sent more than an hour after approval.

A message with a time of its own (send_at) is handed to Telegram right after approval, and Telegram sends it at that time, even
when this server is off. Until then the owner can see it in their own app under Scheduled Messages.

Deleting one of the owner's own messages (unsend) works the same way: a checkbox in the form, and nothing without approval.
"""
import asyncio
import dataclasses
import datetime
import hashlib
import json
import random
import re
import secrets
import time

from pydantic import BaseModel, ConfigDict, Field, create_model
from telethon import errors, functions as f, types as t, utils

from . import guard, view
from .account import Unknown
from .rules import BadTime, why_not

FORM_MOST = 22_000                      # bytes in a whole form: clients accept 32 KB and more, everything around it included
SEND_MOST = 60                          # seconds for one message, including the checks before it
STALE = 3600                            # seconds an approval is good for
KEPT_FOR = 1800                         # seconds a form without an approval can be shown again
BY_ITSELF = 2                           # seconds: an answer that comes faster was given by the client, not by a person
TEXT_MOST, CAPTION_MOST = 4096, 1024    # Telegram's limits in characters, the second one for text under a photo or file
YEAR, ALL = 365 * 86400, 366 * 24         # in seconds; in hours, more than the log keeps in memory
WORDS = ('text', 'edit', 'files')       # what has a text the owner can change in the form
NEW = ('text', 'files', 'sticker', 'gif')
ALBUMS = ({'photo', 'video'}, {'image', 'file'}, {'audio'})     # what Telegram allows in one album
BREAK = '\u23ce'                        # stands for a line break in a text field, since a client may only show one line
LINK = re.compile(r'(?i)\b(?:https?://|www\.|t\.me/|[a-z0-9-]+\.(?:com|net|org|io|gg|me|co|ru|xyz|link|app|dev)\b)')
QUIET = ('read', 'unsend')              # sends nobody a message, so it doesn't count toward the daily limits
DONE = {'sent', 'deleted', 'scheduled', 'held', 'failed', 'unknown', 'stopped', 'taken back'}
STARTED = {'queued', 'sending', 'sent', 'scheduled', 'unknown'}     # what counts toward the daily limits


class Refused(Exception):
    """Why a message, or a whole batch, was refused. `new`: the chats where the reason is that something was written after they were
    read here, {id: (Chat, the newest message that was read)}. The client is shown what that was."""
    def __init__(self, why, new=None):
        super().__init__(why)
        self.new = new or {}


class Outgoing(BaseModel):
    """One message of a batch: exactly one of text, files, sticker, gif, reaction, mark_read, or unsend. Files can have a text
    too."""
    model_config = ConfigDict(extra='forbid')
    chat: int = Field(description='the chat id, as shown by inbox, read_chats, and find_chat')
    to: str = Field(description='the name of the chat exactly as shown there; it has to match the id')
    text: str | None = Field(None, description='the exact text; with files, the caption; with edit, the new text')
    files: list[int] | None = Field(None, description='photos, videos, or files from the owner\'s Saved Messages, by the '
                                    'numbers saved_files shows. They are sent as new messages, several as one album')
    shows: str | None = Field(None, description='with files: what they show, in a few words, because the owner\'s form has no '
                              'pictures')
    sticker: str | None = Field(None, description='a sticker as "pack/number", as shown by the stickers tool')
    gif: str | None = Field(None, description='a saved GIF as "gif/number", as shown by the saved_gifs tool')
    reaction: str | None = Field(None, description='one emoji to react with; reply_to is the message it goes on')
    mark_read: bool = Field(False, description='true: send nothing, just mark the chat as read up to where it was read here')
    reply_to: int | None = Field(None, description='sends it as a direct reply to this message: its number, without the #')
    quote: str | None = Field(None, description='with reply_to: the part of that message to quote, word for word')
    edit: int | None = Field(None, description="the number of one of the owner's own messages, to be replaced with text")
    unsend: int | None = Field(None, description="the number of one of the owner's own messages, to be deleted for everybody. "
                               'Only if the owner asked for exactly that')
    send_at: str | None = Field(None, description='when to send it, in the owner\'s timezone, like "2026-12-31 23:59". Without '
                                'it: right after approval')
    silent: bool = Field(False, description='true: it arrives without a sound')
    first: bool = Field(False, description='true if nobody has ever written in this chat')
    archived: bool = Field(False, description='true only if the owner asked to write to exactly this archived chat')


@dataclasses.dataclass
class Item:
    n: int
    chat: object
    what: str                           # text, files, edit, sticker, gif, reaction, read, unsend
    text: str = ''
    ref: str = ''
    media: list = dataclasses.field(default_factory=list)       # the photos and documents to send
    numbers: tuple = ()                 # files: their message numbers in Saved Messages
    shows: str = ''                     # files: what they are, in words
    marks: tuple = ()                   # what the owner should know about who gets it
    reply_to: int | None = None
    quoted: str = ''
    quote: str = ''                     # the part of it that Telegram shows above the reply
    about: str = ''                     # the full message it answers, edits, or deletes, as it was at that time
    at: float = 0                       # when to send it, if not right away
    when: str = ''                      # the same in the owner's timezone
    silent: bool = False
    archived: bool = False              # the owner asked for this chat, even though it is archived
    seen: tuple = (0, 0)                # the newest and the oldest message of the chat read here by then
    read_at: float = 0                  # and when that was
    new: bool = False                   # it was held back because something was written there since
    before: str = ''                    # the draft, if the owner changed it in the form
    state: str = 'queued'
    why: str = ''
    ids: list = dataclasses.field(default_factory=list)         # the numbers Telegram gave it

    def label(self):
        """What the owner reads before approving. How it is sent comes first, where no name and no text can imitate it."""
        how = ', '.join(x for x in (self.when and f'sends {self.when}', self.silent and 'no sound') if x)
        name = (f'[{how}] ' if how else '') + view.named(self.chat.name) \
            + (f' ({", ".join(self.marks)})' if self.marks else '')
        on = f' (replying to "{view.one_line(self.quote, 160) or self.quoted}")' if self.quoted else ''
        return {
            'text': f'{name}{on}: {self.text}',
            'files': f'{name}{on}: {self.shows}' + (f', with the text: {self.text}' if self.text else ''),
            'edit': f'{name}, change "{self.quoted}" to: {self.text}',
            'sticker': f'{name}{on}: sticker {self.text}',
            'gif': f'{name}{on}: GIF {self.text}',
            'reaction': f'{name}: {self.text} on "{self.quoted}"',
            'read': f'{name}: just mark as read{self.text}',
            'unsend': f'{name}: DELETE your message from {self.text} for everybody: "{self.quoted}"',
        }[self.what]

    def box(self, once):
        """The name of its checkbox in the form. It covers everything that is sent or answered, whether the label shows it or
        not, so an approval is good for exactly this and nothing else."""
        whole = json.dumps([once, self.chat.id, self.what, self.text, self.ref, [m.id for m in self.media], self.numbers,
                            self.reply_to, self.quote, self.about, self.at, self.silent, self.archived, self.seen, self.label()])
        return f'm{self.n}_{hashlib.sha256(whole.encode()).hexdigest()[:12]}'

    def same(self):
        """What it is for the person who gets it. A repeated batch is recognized by this."""
        return self.chat.id, self.what, self.before or self.text, self.ref, self.numbers, self.reply_to, self.at


@dataclasses.dataclass
class Shown:
    """A form as the owner got it."""
    number: int
    messages: list
    once: str                           # a secret in the names of its checkboxes: an approval only fits this one form
    at: float                           # when it was shown, or closed
    open: bool = True                   # it was shown and has no answer yet


@dataclasses.dataclass
class Batch:
    id: str
    items: list
    made: float
    stopped: str = ''                   # why the rest is held back
    done: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)


class Outbox:
    def __init__(self, account, store, rules, now=time.time, sleep=asyncio.sleep, between=random.uniform):
        self.account, self.client, self.store = account, account.client, store
        self.rules = rules                              # a function that returns the current rules, or None
        self.now, self.sleep, self.between = now, sleep, between
        self.queue, self.batches, self.task = asyncio.Queue(), {}, None
        self.forms, self.count = {}, 0                  # {key: Shown} without an approval, and how many there have been
        self._after_a_stop()

    def _after_a_stop(self):
        """Nothing is sent by itself after a restart, and a message that broke off halfway is never sent again."""
        for (rid, n), entry in self.store.logged(24 * 7).items():
            if entry.get('state') in ('queued', 'sending'):
                state = 'stopped' if entry['state'] == 'queued' else 'unknown'
                self.store.log(batch=rid, n=n, state=state, why='the server was restarted before it was sent'
                               if state == 'stopped' else 'the server stopped while sending it: check the chat')

    # before approval

    async def examine(self, messages):
        """([Item], [what is left out and why], the chats with something new, like in Refused) for a batch that can be shown to the
        owner. Refused if nothing in it can."""
        rules, left, items, new = self.rules(), [], [], {}
        if rules is None:
            raise Refused('the rules file can\'t be read, so nothing is sent')
        if not self.account.me:
            raise Refused('nobody is signed in')
        if rest := self._rest():
            raise Refused(rest)
        if not messages:
            raise Refused('the batch is empty')
        if len(messages) > rules.limits['batch']:
            raise Refused(f'{len(messages)} messages are too many for one batch (limit: {rules.limits["batch"]})')
        for n, m in enumerate(messages, 1):
            try:
                items.append(await self._one(n, m, rules))
            except (Refused, LookupError) as e:
                left.append((n, m.to, str(e)))
                new |= getattr(e, 'new', {})
            except (errors.BadRequestError, errors.ForbiddenError) as e:        # Telegram doesn't let the owner in there
                left.append((n, m.to, self._plain(e)))
            except ValueError:                                                  # the library has no address for it
                left.append((n, m.to, 'this chat can\'t be reached'))
        for r in self.batches.values():
            if items and any(i.state in STARTED for i in r.items) and self.now() - r.made < 1800 \
                    and [i.same() for i in items] == [i.same() for i in r.items]:
                raise Refused(f'this exact batch is already being sent as {r.id}')
        items = self._fitting(items, rules, left)
        left = [f'message {n} ({view.one_line(to, 40)}): {why}' for n, to, why in sorted(left)]
        if not items:
            raise Refused('\n'.join(left), new)
        return items, left, new

    async def _one(self, n, m, rules):
        kinds = [k for k in ('files', 'text', 'sticker', 'gif', 'reaction', 'mark_read', 'unsend') if getattr(m, k)]
        if len(kinds) != 1 and kinds != ['files', 'text']:
            raise Refused('it needs exactly one of text, files, sticker, gif, reaction, mark_read, unsend')
        what = {'mark_read': 'read'}.get(kinds[0], kinds[0])
        if m.edit is not None:
            if what != 'text' or m.reply_to is not None:
                raise Refused('an edit can only have text')
            what = 'edit'
        if what == 'unsend' and m.reply_to is not None:
            raise Refused('unsend only takes the number')
        if m.send_at and what not in NEW:
            raise Refused('only a text, files, a sticker, or a GIF can be scheduled')
        if m.quote and (m.reply_to is None or what not in NEW):
            raise Refused('a quote needs reply_to, the message it comes from')
        try:
            chat = await self.account.find(m.chat)
        except Unknown as e:
            raise Refused(str(e)) from None
        if ' '.join(m.to.split()).strip('"').casefold() != chat.name.casefold():
            raise Refused(f'chat {m.chat} is "{chat.name}", not "{view.one_line(m.to, 48)}"')
        why = why_not(rules, chat, m.archived)
        if why:
            raise Refused(why)
        if what == 'unsend' and chat.kind == 'self':
            raise Refused('the owner deletes things in Saved Messages themselves')
        item = Item(n, chat, what, reply_to=m.reply_to, archived=m.archived and chat.archived, silent=m.silent and what in NEW)
        if m.send_at:
            item.at = self._at(m.send_at, rules)
            item.when = self._time(item.at)
        if chat.kind != 'self':
            item.marks = await self._marks(chat)
            item.seen, item.read_at = await self._read(chat, rules)
            if what in NEW and chat.kind == 'person' and m.first != (chat.top == 0):
                raise Refused('nobody has ever written in this chat: set "first": true' if chat.top == 0
                              else 'this is not the first message in this chat')
        if what in ('text', 'edit'):
            item.text = self._text(m.text, rules)
        elif what == 'files':
            item.text = self._text(m.text or '', rules, CAPTION_MOST)
            item.numbers = tuple(m.files)
            item.media, item.shows = await self._files(m.files, m.shows)
        elif what in ('sticker', 'gif'):
            item.ref = view.one_line(m.sticker or m.gif)
            try:
                document = await (self.account.sticker(m.sticker) if m.sticker else self.account.gif(m.gif))
            except Unknown as e:
                raise Refused(str(e)) from None
            shows = rules.shows(self.store.labels(), document.id)
            if shows is None:
                raise Refused(f'{item.ref} is not one that can be sent')
            if not self.store.has_looked(str(document.id)):
                raise Refused(f'look at {item.ref} first')
            item.media, item.text = [document], f'{self.account._emoji(document)} ({shows or item.ref})'.strip()
        elif what == 'reaction':
            item.text = m.reaction.strip()
            if not item.text or len(item.text) > 8 or any(c.isalnum() or c.isspace() for c in item.text):
                raise Refused('a reaction is a single emoji')
            if m.reply_to is None:
                raise Refused('a reaction needs reply_to, the message it goes on')
        elif what == 'read' and await self.account.skipped(chat, item.seen[1]):
            item.text = ' (it has older unread messages that were never shown here)'
        about = {'edit': m.edit, 'unsend': m.unsend}.get(what, m.reply_to)
        if about is not None:
            found = (await self.account.by_id(chat, [about])).get(about)
            if found is None:
                raise Refused(f'there is no message #{about} in this chat')
            item.reply_to, item.quoted, item.about = about, view.quoted(found), view.mark(found)
            if what in ('edit', 'unsend') and not found.out:
                raise Refused(f'#{about} is not the owner\'s own message')
            if what == 'edit':
                self._editable(found)
            elif what == 'unsend':
                item.text = self._time(found.date.timestamp())
            if m.quote:                                         # Telegram wants it exactly as it was written
                item.quote = m.quote.strip()
                if not item.quote or item.quote not in (found.message or '') or view.length(item.quote) > CAPTION_MOST:
                    raise Refused(f'#{about} does not say "{view.one_line(m.quote)}"')
        return item

    async def _marks(self, chat):
        """What the owner should know beyond the name: another chat looks the same, or they never wrote there. A stranger can
        copy a friend's name and picture, and then ask for something meant for the friend."""
        everybody = [*(await self.account.chats()).values(), *(await self.account.people()).values()]
        new = chat.kind == 'person' and not await self.account.has_written(chat)
        twin = any(c.id != chat.id and view.alike(c.name, chat.name) for c in everybody)
        return (*([f'@{chat.username}' if chat.username else f'{chat.kind} {chat.id}'] if new or twin else []),
                *(['you have never messaged them'] if new else []), *(['archived'] if chat.archived else []))

    async def _read(self, chat, rules):
        """What was read of the chat here, ((the newest message, the oldest one with nothing skipped in between), when). It counts no
        matter how long ago that was, as long as nobody has written there since."""
        top, at, low = self.store.seen(chat.id) or (0, 0, 0)
        if not at:
            raise Refused('read the chat first, then answer: it was never read here')
        if self.now() - at > rules.limits['read_hours'] * 3600 and chat.top > top \
                and (new := self._new(*await self.account.news(chat, top, everybody=True), at)):
            raise Refused(new, {chat.id: (chat, top)})
        return (top, low), at

    def _new(self, theirs, own, at):
        """What was written in a chat after it was read here, in words, or ''."""
        read = f'since the chat was read here ({self._time(at)})'
        return f'{theirs} new message{"s" * (theirs > 1)} came in {read}' if theirs else f'the owner has written there {read}' if own else ''

    def _at(self, text, rules):
        """The time a scheduled message is sent."""
        try:
            at = rules.moment(text).timestamp()
        except BadTime as e:
            raise Refused(str(e)) from None
        if ':' not in text:
            raise Refused('send_at needs a time of day too, like "2026-12-31 23:59"')
        if not self.now() + 60 <= at <= self.now() + YEAR:
            raise Refused(f'{self._time(at)} is not between a minute and a year from now')
        return at

    async def _files(self, numbers, shows):
        """([photo or document], what they are in words) for these messages in the owner's Saved Messages."""
        shows = view.one_line(shows, 120)
        if not shows:
            raise Refused('say in "shows" what the files show: the owner\'s form has no pictures')
        if len(numbers) > 10 or len(set(numbers)) < len(numbers):
            raise Refused('an album can have up to ten files, each of them once')
        have, kinds = await self.account.saved(numbers), []
        for n in numbers:
            kind = view.media_kind(have[n]) if n in have and not view.once(have[n]) else ''
            if not kind:
                raise Refused(f'there is no photo, video, or file #{n} in Saved Messages: saved_files shows what is there')
            if kind in ('sticker', 'gif') and self.store.labels().get(str(have[n].document.id)) == '':
                raise Refused(f'#{n} in Saved Messages is one that is never sent')
            if not self.store.has_looked(f'saved/{n}'):
                raise Refused(f'look at #{n} with saved_files first')
            kinds.append(kind)
        if len(kinds) > 1 and not any(set(kinds) <= together for together in ALBUMS):
            raise Refused('an album can have photos and videos, or files, or music: send the others separately')
        what = view.describe(have[numbers[0]])[1:-1] if len(numbers) == 1 else f'album of {len(numbers)}'
        return [have[n].photo or have[n].document for n in numbers], f'{what} ({shows})'

    def _text(self, text, rules, most=TEXT_MOST):
        out = view.tidy(text)
        if out != view.clean(out):
            raise Refused('the text has invisible characters in it')
        if word := view.disguised(out):
            raise Refused(f'"{view.one_line(word, 40)}" has look-alike letters from another alphabet')
        if view.length(out) > most:
            raise Refused(f'the text is longer than Telegram\'s limit of {most} characters' + ' for a caption' * (most < TEXT_MOST))
        for piece in rules.refuse:
            if piece in out:
                raise Refused(f'the owner never writes "{piece}"')
        return out

    def _editable(self, m):
        if m.action is not None or m.fwd_from or view.media_kind(m) or not m.message:
            raise Refused(f'#{m.id} is not a text message that can be edited')
        age = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc) - m.date
        if age > datetime.timedelta(hours=47):
            raise Refused(f'#{m.id} is older than the two days Telegram allows for edits')

    def _fitting(self, items, rules, left):
        """The items that stay within the daily limits, don't repeat something, and fit in one form. Once the form is full,
        everything after that waits too: a second message is never sent before the first."""
        limits, out, same, room = rules.limits, [], {}, FORM_MOST
        past = [e for e in self.store.logged().values() if e.get('state') in STARTED and e.get('what') not in QUIET]
        count = len(past)
        firsts, links = sum(bool(e.get('first')) for e in past), sum(bool(LINK.search(e.get('text', ''))) for e in past)
        for e in past:
            if e.get('what') == 'text':
                same.setdefault(self._flat(e.get('text', '')), set()).add(e['chat'])
        for i in items:
            new, first, link = i.what not in QUIET, self._is_first(i), i.what not in QUIET and bool(LINK.search(i.text))
            chats = same.get(self._flat(i.text), set()) if i.what == 'text' and len(self._flat(i.text)) > 20 else set()
            if new and count >= limits['day']:
                why = f'the daily limit is {limits["day"]} messages, and that many were sent or are in this batch'
            elif first and firsts >= limits['first_day']:
                why = f'more than {limits["first_day"]} first messages to new people in a day looks like spam'
            elif link and links >= limits['links_day']:
                why = f'more than {limits["links_day"]} messages with a link in a day looks like spam'
            elif i.chat.id in chats:
                why = 'the same text was sent to this chat within a day, or is already in this batch'
            elif len(chats) >= limits['same_text']:
                why = f'the same text to more than {limits["same_text"]} chats looks like spam'
            elif (room := room - self._length(i)) < 0 and out:
                why = 'the form is full: send it in the next batch'
            else:
                out.append(i)
                count, firsts, links = count + new, firsts + first, links + link
                if i.what == 'text':
                    same.setdefault(self._flat(i.text), set()).add(i.chat.id)
                continue
            left.append((i.n, i.chat.name, why))
        return out

    @staticmethod
    def _flat(text):
        return ' '.join(text.casefold().split())

    @staticmethod
    def _length(item):
        """Bytes a message takes in the form, not counting the field for its text: the start of a long one is in there twice."""
        label = item.label()
        return len(label.encode()) + (len(label[:200].encode()) + 40 if len(label) > 240 else 0) + 120

    @staticmethod
    def _is_first(item):
        return item.chat.kind == 'person' and item.chat.top == 0

    @staticmethod
    def key(messages):
        """A fingerprint of what a batch asks for, to find its form again."""
        return hashlib.sha256(json.dumps([m.model_dump() for m in messages]).encode()).hexdigest()

    def _kept(self):
        """The forms without an approval: a closed one for half an hour, one that is still open for a day."""
        self.forms = {k: x for k, x in self.forms.items() if x.at > self.now() - (86400 if x.open else KEPT_FOR)}
        return self.forms

    def form(self, messages, items, left):
        """(the question, the form) for the owner: a checkbox per message, all checked, and a field to change each text."""
        key, asks = self.key(messages), ''
        shown = self._kept().get(key)
        if shown is None or not shown.open:
            self.count += shown is None
            shown = self.forms[key] = Shown(shown.number if shown else self.count, messages, secrets.token_hex(8), self.now())
        if left:
            asks = '\n\nLeft out:\n' + '\n'.join([*left[:20], *([f'and {len(left) - 20} more'] if len(left) > 20 else [])])
        texts = [i for i in items if i.what in WORDS and i.text and BREAK not in i.text]
        room = FORM_MOST - sum(map(self._length, items)) - len(asks.encode())
        change = sum(len(i.text.encode()) + 180 for i in texts) <= room
        fields = {}
        for i in items:
            label, box = i.label(), i.box(shown.once)
            short = label if len(label) <= 240 else label[:200].rstrip() + '... (full text below)'
            fields[box] = (bool, Field(True, title=short, description=label if short != label else None))
            if change and i in texts:
                fields[f't{box[1:]}'] = (str | None, Field(i.text.replace('\n', f' {BREAK} '),
                                                           title=f'Text for {view.one_line(i.chat.name, 40)}'))
        gone = sum(i.what == 'unsend' for i in items)
        new, does = len(items) - gone, []
        if new:
            does.append(f'send {f"these {new} messages" if new > 1 else "this message"} from your Telegram account')
        if gone:
            does.append(f'delete {f"{gone} of your messages" if gone > 1 else "one of your messages"} for everybody')
        does = ', and '.join(does)
        how = '' if not texts else ' This form is too long to change texts in it.' if not change else \
            ' You can change a text in the field below it' + (f' ({BREAK} is a new line).' if any('\n' in i.text for i in texts) else '.')
        return (f'{does[0].upper()}{does[1:]}? Uncheck anything you don\'t want{"" if gone else " to send"}.{how}{asks}',
                create_model('Messages', **fields))

    # after approval

    def closed(self, key, how):
        """The owner didn't approve it: the form is kept, to be shown again. Returns what the reader is told."""
        shown = self._kept().get(key)
        if shown is None:                                       # the server was restarted while it was open
            return 'The owner did not approve it, so nothing was sent.'
        took, shown.open, shown.at = self.now() - shown.at, False, self.now()
        print(f'a form with {len(shown.messages)} messages was not approved: {how} after {took:.0f} s', flush=True)
        if how == 'unable':
            said = 'This client can\'t show the owner a form (MCP calls that elicitation).'
        elif took < BY_ITSELF:
            said = 'The answer came right away, so this client most likely never showed the owner the form.'
        elif how == 'decline':
            said = 'The owner said no.'
        else:
            said = 'The owner closed the form, or the client could not show it.'
        return (f'{said} Nothing was sent. Form {shown.number} is kept for 30 minutes: show_form_again shows it to them once more, '
                'if they want that.')

    def is_open(self, key):
        """Whether the owner has a form for these messages in front of them, or just answered it."""
        return key in (kept := self._kept()) and kept[key].open

    def again(self, number=None):
        """The messages of a form that was not approved; without a number, of the last one."""
        found = [x for x in self._kept().values() if number in (None, x.number)]
        if not found:
            raise Refused('that form is gone: send the messages again with send_messages')
        return max(found, key=lambda x: (x.at, x.number)).messages

    def answered(self, items, key, answer):
        """([what the owner checked, with the texts as they left them], [what is not sent anyway]). The form is used up after
        this."""
        shown = self._kept().get(key)
        if shown is None or not shown.open:
            raise Refused('this form was already answered: one approval never sends twice')
        del self.forms[key]
        given, boxes, checked, other = answer.model_dump(exclude_unset=True), type(answer).model_fields, [], []
        for i in items:
            box, name = i.box(shown.once), f'message {i.n} ({i.chat.name})'
            if box not in boxes:
                other.append(f'{name} no longer matches the form, so it was not sent')
            elif given.get(box) is True:
                field, most = given.get(f't{box[1:]}'), CAPTION_MOST if i.what == 'files' else TEXT_MOST
                text = i.text if field is None else view.typed(field.replace(BREAK, '\n'))
                if not text and i.text and i.what != 'files':
                    other.append(f'{name} was not sent: the owner deleted its whole text')
                    continue
                if view.length(text) > most:
                    other.append(f'{name} was not sent: the owner\'s own text is longer than Telegram\'s limit of {most} characters')
                    continue
                if text != i.text and text != view.typed(i.text):
                    i.before, i.text = i.text, text
                checked.append(i)
        return checked, other

    def add(self, items):
        rid, number = self._time(self.now(), '%m%d-%H%M%S'), 1
        while rid in self.batches:
            number += 1
            rid = f'{rid.split("+")[0]}+{number}'
        found = Batch(rid, items, self.now())
        for i in items:
            more = {'before': i.before} if i.before else {}
            self.store.log(batch=rid, n=i.n, chat=i.chat.id, to=i.chat.name, user=i.chat.username, what=i.what, text=i.text,
                           ref=i.ref or i.shows, reply_to=i.reply_to, first=self._is_first(i), seen=i.seen[0],
                           state='queued', **more)
            if i.before:
                self.store.edited(chat=i.chat.id, to=i.chat.name, before=i.before, after=i.text)
        self.batches[rid] = found
        self.queue.put_nowait(found)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._work())
        return found

    def _end(self, r, item, state, why=''):
        item.state, item.why = state, why
        gave = {'at': item.at, 'later': item.ids} if state == 'scheduled' else {'ids': item.ids} if item.ids else {}
        self.store.log(batch=r.id, n=item.n, state=state, why=why, **gave)

    async def _work(self):
        while True:
            r = await self.queue.get()
            before = None
            try:
                for item in r.items:
                    await self._wait(r, self.pause(before, item))
                    if r.stopped:
                        self._end(r, item, 'stopped', r.stopped)
                        continue
                    await self._try(r, item)
                    before = item
            finally:
                print(f'batch {r.id}: ' + ', '.join(f'{sum(i.state == s for i in r.items)} {s}' for s in sorted(
                    {i.state for i in r.items})), flush=True)
                r.done.set()

    def pause(self, before, item):
        """Seconds to wait before a message: longer between two chats, and longer for a longer text. A scheduled one doesn't
        need that pace."""
        typing = min(8.0, 0.04 * len(item.text)) if item.what in WORDS and not item.at else 0
        if before is None:
            return typing / 2
        return typing + (self.between(1.5, 3.5) if before.chat.id == item.chat.id or item.at else self.between(4, 10))

    async def _try(self, r, item):
        """Send one message and record what happened to it."""
        try:
            for turn in range(4):
                try:
                    async with asyncio.timeout(SEND_MOST):
                        with guard.no_waiting():
                            return await self._send(r, item)
                except errors.SlowModeWaitError as e:
                    return self._end(r, item, 'held', f'this group allows one message every {e.seconds} seconds')
                except errors.FloodWaitError as e:              # refused, so it was not sent
                    if turn == 3 or e.seconds > 120:
                        self.store.rest(self.now() + e.seconds)
                        return self._end(r, item, 'held', self._halt(f'Telegram asked for a pause of {max(1, e.seconds // 60)} minutes'))
                    self._end(r, item, 'queued', 'Telegram asked for a short pause')
                    await self._wait(r, e.seconds + 1)
        except errors.PeerFloodError:
            self.store.rest(self.now() + 86400)
            self._end(r, item, 'failed', self._halt('Telegram limited this account for writing to too many people: nothing '
                                                    'is sent for a day'))
        except TimeoutError as e:                               # the library would still send it once the connection is back,
            self._unclear(r, item, e)                           # no matter how late, so this connection is given up
            self.account.broken = True
            self._halt('Telegram did not answer')
        except (errors.ServerError, errors.TimedOutError) as e:  # Telegram's own trouble: it may have been sent
            self._unclear(r, item, e)
        except errors.RPCError as e:
            self._end(r, item, 'failed', self._plain(e))
        except guard.NotAllowed as e:
            self._end(r, item, 'held', str(e))
        except Exception as e:                                  # the connection broke, or worse
            self._unclear(r, item, e)

    async def _wait(self, r, seconds):
        """In small steps, so a stop takes effect right away."""
        while seconds > 0 and not r.stopped:
            await self.sleep(min(1.0, seconds))
            seconds -= 1

    def _halt(self, why):
        """Stops every batch, not just this one."""
        self.stop(why)
        return why

    def _rest(self):
        until = self.store.state.get('rest_until', 0)
        return f'Telegram asked this account to stop writing for a while: nothing is sent until {self._time(until)}' \
            if self.now() < until else ''

    def _unclear(self, r, item, e):
        if item.state == 'sending':
            where = 'check the chat' + ' and its Scheduled Messages' * bool(item.at)
            self._end(r, item, 'unknown', f'something went wrong while sending it ({type(e).__name__}): {where}')
        elif item.state not in ('sent', 'deleted', 'scheduled'):
            self._end(r, item, 'failed', f'something went wrong before it was sent ({type(e).__name__})')

    @staticmethod
    def _plain(e):
        name = type(e).__name__.removesuffix('Error')
        return {'ChatWriteForbidden': 'the owner is not allowed to write in this chat',
                'UserIsBlocked': 'this person has blocked the account',
                'UserPrivacyRestricted': 'this person\'s privacy settings do not allow it',
                'MessageNotModified': 'the new text is the same as the old one',
                'MessageDeleteForbidden': 'Telegram does not allow deleting this message for everybody',
                'ReactionInvalid': 'this chat does not allow that reaction',
                'QuoteTextInvalid': 'Telegram can\'t find that quote in the message',
                'ScheduleTooMuch': 'this chat already has a hundred scheduled messages, and Telegram allows no more',
                'AllowPaymentRequired': 'this person only takes paid messages'}.get(name, f'Telegram refused it ({name})')

    async def _send(self, r, item):
        rules, chats = self.rules(), await self.account.chats()
        self.client.refused = frozenset(c.id for c in chats.values()            # the guard's own list
                                        if why_not(rules, c, item.archived and c.id == item.chat.id))
        chat = await self.account.again(chats.get(item.chat.id, item.chat))
        why = why_not(rules, chat, item.archived) or await self._changed(r, item, chat)
        if why:
            return self._end(r, item, 'held', why)
        (seen, low), peer = item.seen, chat.peer
        skipped = await self.account.skipped(chat, low)
        if r.stopped:                                           # during a pause, or during the checks above
            return self._end(r, item, 'stopped', r.stopped)
        self._end(r, item, 'sending')
        gone = 0
        with guard.sending():
            if item.what in NEW:
                item.ids = await self._post(peer, item)
            elif item.what == 'edit':
                item.ids = [(await self.client.edit_message(peer, item.reply_to, item.text, parse_mode=None)).id]
            elif item.what == 'reaction':
                await self.client(f.messages.SendReactionRequest(
                    peer, item.reply_to, reaction=[t.ReactionEmoji(item.text)]))
            elif item.what == 'unsend':
                gone = await self._delete(chat, item.reply_to)
            elif seen:
                await self.client.send_read_acknowledge(peer, max_id=seen)
        if item.at:                                             # nobody was answered yet, so nothing is marked as read
            self._end(r, item, 'scheduled')
        elif item.what == 'unsend':
            self._end(r, item, *(('deleted',) if gone else ('failed', 'Telegram deleted nothing: check the chat')))
        else:
            self._end(r, item, 'sent', 'left unread: it has older messages that were never shown here'
                      if skipped and item.what != 'read' else '')
        with guard.sending():                                   # it was sent: nothing below may say otherwise
            try:
                if chat.kind != 'self' and item.what in (*NEW, 'reaction') and not item.at and seen and not skipped:
                    await self.client.send_read_acknowledge(peer, max_id=seen)
                await self.client(f.account.UpdateStatusRequest(offline=True))
            except Exception as e:
                print(f'batch {r.id}: message {item.n} was sent, but not the read mark after it ({type(e).__name__})',
                      flush=True)

    async def _post(self, peer, item):
        """The one place where something new is sent. Returns the numbers Telegram gave it. A text is sent as is, with no
        formatting read into it, and a photo or file as a new message from the owner, not as a forward."""
        how = {'silent': item.silent or None,
               'schedule_date': datetime.datetime.fromtimestamp(item.at, datetime.timezone.utc) if item.at else None,
               'reply_to': t.InputReplyToMessage(item.reply_to, quote_text=item.quote or None) if item.reply_to else None}
        media, words = [utils.get_input_media(m) for m in item.media], item.text if item.what == 'files' else ''
        if item.what == 'text':
            request = f.messages.SendMessageRequest(peer, item.text, **how)
        elif len(media) == 1:
            request = f.messages.SendMediaRequest(peer, media[0], words, **how)
        else:
            request = f.messages.SendMultiMediaRequest(
                peer, [t.InputSingleMedia(m, '' if n else words) for n, m in enumerate(media)], **how)
        found = await self.client(request)
        if isinstance(found, t.UpdateShortSentMessage):
            return [found.id]
        gave = {u.random_id: u.id for u in getattr(found, 'updates', ()) if isinstance(u, t.UpdateMessageID)}
        return [gave[x.random_id] for x in getattr(request, 'multi_media', [request]) if x.random_id in gave]

    async def _delete(self, chat, number):
        """The one place where something is deleted. Returns how many messages that were. Large groups and channels number their
        messages separately, so there the request has to name the chat."""
        request = f.channels.DeleteMessagesRequest(chat.peer, [number]) if isinstance(chat.peer, t.InputPeerChannel) \
            else f.messages.DeleteMessagesRequest([number], revoke=True)
        with guard.unsending(chat.id, number):
            return (await self.client(request)).pts_count

    async def _changed(self, r, item, chat):
        """What changed since the owner approved it that they have to see first, or ''."""
        if self.now() - r.made > STALE:
            return 'the approval is more than an hour old'
        if rest := self._rest():
            return rest
        if item.at and item.at < self.now() + 20:
            return f'{item.when} passed before it could be handed to Telegram'
        if item.reply_to:
            found = (await self.account.by_id(chat, [item.reply_to])).get(item.reply_to)
            if found is None or view.mark(found) != item.about:
                does = {'edit': 'edits', 'unsend': 'deletes'}.get(item.what, 'replies to')
                return f'the message it {does} was changed or deleted'
        if item.what == 'files':                                # fetched again: Telegram's permission to use a file expires
            have = await self.account.saved(item.numbers)
            media = [have[n].photo or have[n].document for n in item.numbers if n in have]
            if [getattr(m, 'id', 0) for m in media] != [m.id for m in item.media]:
                return 'the files in Saved Messages were changed or deleted'
            item.media = media
        if chat.kind != 'self' and item.what in NEW:
            theirs, own = await self.account.news(chat, item.seen[0])
            if new := self._new(theirs if chat.kind == 'person' else 0, own, item.read_at):
                item.new = True
                return new
        return ''

    def stop(self, why='stopped on request'):
        """Hold back everything that has not been sent yet, and say how many messages that is."""
        left = 0
        for r in self.batches.values():
            if not r.done.is_set() and not r.stopped:
                r.stopped = why
                left += sum(i.state == 'queued' for i in r.items)
        return left

    async def unschedule(self, rid, n):
        """Take back a scheduled message, and say who would have gotten it. Only works for messages in this log."""
        entry = self.store.waiting().get((rid, n))
        if entry is None:
            raise Refused('there is no such scheduled message: send_status lists them')
        mine, everybody = entry['chat'] == self.account.me.id, await self.account.chats() | await self.account.people()
        if not mine and entry['chat'] not in everybody:
            raise Refused('that chat is gone')
        try:
            with guard.sending():
                await self.client(f.messages.DeleteScheduledMessagesRequest(
                    t.InputPeerSelf() if mine else everybody[entry['chat']].peer, entry['later']))
        except errors.BadRequestError:
            raise Refused('Telegram no longer has that scheduled message: it was sent, or the owner deleted it') from None
        self.store.log(batch=rid, n=n, state='taken back', why='')
        return entry['to']

    def came(self, batches):
        """The chats of messages in these batches that were held back because something was written there, like in Refused. Without
        those that were read here since."""
        return {i.chat.id: (i.chat, i.seen[0]) for r in batches for i in r.items
                if i.new and (self.store.seen(i.chat.id) or (0,))[0] <= i.seen[0]}

    async def idle(self, seconds, batches):
        """Wait until nothing in these batches is being sent, for this many seconds at most."""
        try:
            async with asyncio.timeout(seconds):
                for r in batches:
                    await r.done.wait()
        except TimeoutError:
            pass

    def end(self):
        """Stop the worker. A message still being sent after this is called unknown at the next start."""
        if self.task is not None:
            self.task.cancel()

    def _time(self, at, form=''):
        """A moment in the owner's timezone, with its year if that isn't this one."""
        rules = self.rules()
        day, today = (datetime.datetime.fromtimestamp(x, rules.tz if rules else None) for x in (at, self.now()))
        return day.strftime(form or ('%a %d %b %H:%M' if day.year == today.year else '%a %d %b %Y %H:%M'))

    def report(self, rid=None, hours=24, marks=None):
        """What happened to the messages, according to the log: those of one batch, or of the last hours, followed by what is
        scheduled. `marks`: {(batch, number): what to add to a scheduled one}."""
        lines, last, waiting, marks = [], None, self.store.waiting(), marks or {}
        for (found, n), e in self.store.logged(ALL if rid else hours).items():
            if found != rid if rid else (found, n) in waiting:
                continue
            if found != last:
                lines.append(f'batch {found}')
                last = found
            state = e['state'] if e['state'] != 'scheduled' else \
                f'scheduled for {self._time(e["at"])}' if e['at'] > self.now() else f'was scheduled for {self._time(e["at"])}'
            why = '; '.join(x for x in (e.get('why'), 'the owner changed the text' if e.get('before') else '') if x)
            lines.append(f'  {n}. {self._told(e)} -> {state}{f" ({why})" if why else ""}{marks.get((found, n), "")}')
        if waiting and not rid:
            lines.append(f'{len(waiting)} scheduled (unschedule takes one back)')
            lines += [f'  batch {found}, message {n}: {self._time(e["at"])} | {self._told(e)}{self._still(e)}{marks.get((found, n), "")}'
                      for (found, n), e in waiting.items()]
        return '\n'.join(lines) or (f'there was no batch {rid} in the last week' if rid else 'nothing was sent in that time')

    def when(self, entry):
        return self._time(entry['at'])

    def waits(self, chat):
        """What is scheduled for this chat, one line each."""
        return [f'scheduled here: message {n} of batch {found}, {self._time(e["at"])}, {self._told(e, 400)}{self._still(e)}'
                for (found, n), e in self.store.waiting().items() if e['chat'] == chat.id]

    @staticmethod
    def _told(e, most=60):
        what, said, ref = e.get('what', ''), view.one_line(e.get('text', ''), most), e.get('ref', '')
        parts = (ref, said and f'with "{said}"') if what == 'files' else \
            ({'text': '', 'read': 'mark as read', 'unsend': 'delete the message from'}.get(what, what), said, ref)
        return f'{view.named(e.get("to", ""))}: {" ".join(x for x in parts if x)}'

    def _still(self, e):
        """Telegram sends it by itself, even if the owner's rules say no by now."""
        rules = self.rules()
        never = rules and rules.is_never(e['chat'], e.get('to', ''), e.get('user', ''))
        return ' (THIS CHAT IS NEVER MESSAGED ANYMORE: take it back now)' if never else ''
