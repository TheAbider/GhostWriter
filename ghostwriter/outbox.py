"""Sending: a batch of messages is checked as a whole, shown to the owner as a form, and then sent slowly.

  examine   checks every message against the owner's rules; a single problem stops the whole batch
  form      what the client shows the owner: a checkbox per message, with its exact text and who gets it
  answered  what the owner checked. A checkbox only counts for exactly what it showed, and a form works only once
  add       puts those messages in the queue; the worker sends them at a human pace
  worker    looks at each chat again right before sending. If the person wrote in the meantime, or the owner did, or the
            message being answered was changed, that message is held back. A chat is marked as read only after its answer
            was sent, only up to the last message read here, and not at all if it has older unread messages that were
            never shown. A message that broke off while being sent is never sent twice, and nothing is sent more than an
            hour after approval.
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
from telethon import errors, functions as f, types as t

from . import guard, view
from .rules import why_not

FORM_MOST = 22_000                      # characters in a whole form: clients accept 32 KB and more, everything around it included
SEND_MOST = 60                          # seconds for one message, including the checks before it
STALE = 3600                            # seconds an approval is good for
LINK = re.compile(r'(?i)\b(?:https?://|www\.|t\.me/|[a-z0-9-]+\.(?:com|net|org|io|gg|me|co|ru|xyz|link|app|dev)\b)')
DONE = {'sent', 'held', 'failed', 'unknown', 'stopped'}
STARTED = {'queued', 'sending', 'sent', 'unknown'}          # what counts toward the daily limits


class Refused(Exception):
    """Why a batch was refused, one line per problem."""


class Outgoing(BaseModel):
    """One message of a batch: exactly one of text, sticker, gif, reaction, or mark_read."""
    model_config = ConfigDict(extra='forbid')
    chat: int = Field(description='the chat id, as shown by inbox, read_chats, and find_chat')
    to: str = Field(description='the name of the chat exactly as shown there; it has to match the id')
    text: str | None = Field(None, description='the exact text; with edit, the new text')
    sticker: str | None = Field(None, description='a sticker as "pack/number", as shown by the stickers tool')
    gif: str | None = Field(None, description='a saved GIF as "gif/number", as shown by the saved_gifs tool')
    reaction: str | None = Field(None, description='one emoji to react with; reply_to is the message it goes on')
    mark_read: bool = Field(False, description='true: send nothing, just mark the chat as read up to where it was read here')
    reply_to: int | None = Field(None, description='the number of the message this replies to, without the #')
    edit: int | None = Field(None, description="the number of one of the owner's own messages, to be replaced with text")
    first: bool = Field(False, description='true if nobody has ever written in this chat')


@dataclasses.dataclass
class Item:
    n: int
    chat: object
    what: str                           # text, edit, sticker, gif, reaction, read
    text: str = ''
    ref: str = ''
    document: object = None
    marks: tuple = ()                   # what the owner should know about who gets it
    reply_to: int | None = None
    quoted: str = ''
    about: str = ''                     # the full message it answers or edits, as it was at that time
    seen: tuple = (0, 0)                # the newest and the oldest message of the chat read here by then
    state: str = 'queued'
    why: str = ''
    id: int = 0

    def label(self):
        """What the owner reads before approving."""
        name = view.named(self.chat.name) + (f' ({", ".join(self.marks)})' if self.marks else '')
        on = f' (replying to "{self.quoted}")' if self.quoted else ''
        return {
            'text': f'{name}{on}: {self.text}',
            'edit': f'{name}, change "{self.quoted}" to: {self.text}',
            'sticker': f'{name}{on}: sticker {self.text}',
            'gif': f'{name}{on}: GIF {self.text}',
            'reaction': f'{name}: {self.text} on "{self.quoted}"',
            'read': f'{name}: just mark as read{self.text}',
        }[self.what]

    def box(self, once):
        """The name of its checkbox in the form. It covers everything that is sent or answered, whether the label shows it or
        not, so an approval is good for exactly this and nothing else."""
        whole = json.dumps([once, self.chat.id, self.what, self.text, self.ref, str(getattr(self.document, 'id', '')),
                            self.reply_to, self.about, self.seen, self.label()])
        return f'm{self.n}_{hashlib.sha256(whole.encode()).hexdigest()[:12]}'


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
        self.shown = {}                                 # forms the owner has not answered yet: {key: (a secret, when)}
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
        """[Item] for a batch that can be shown to the owner, or Refused with every problem in it."""
        rules, wrong, items = self.rules(), [], []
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
                wrong.append(f'message {n} ({view.one_line(m.to, 40)}): {e}')
        if not wrong:
            wrong = self._over(items, rules)
        if not wrong and sum(len(i.label()) for i in items) + 120 * len(items) > FORM_MOST:
            wrong = ['the batch is too long for one form: split it in two']
        if wrong:
            raise Refused('\n'.join(wrong))
        return items

    async def _one(self, n, m, rules):
        from .account import Unknown
        kinds = [k for k in ('text', 'sticker', 'gif', 'reaction', 'mark_read') if getattr(m, k)]
        if len(kinds) != 1:
            raise Refused('it needs exactly one of text, sticker, gif, reaction, mark_read')
        what = {'mark_read': 'read'}.get(kinds[0], kinds[0])
        if m.edit is not None:
            if what != 'text' or m.reply_to is not None:
                raise Refused('an edit can only have text')
            what = 'edit'
        try:
            chat = await self.account.find(m.chat)
        except Unknown as e:
            raise Refused(str(e)) from None
        if ' '.join(m.to.split()).strip('"').casefold() != chat.name.casefold():
            raise Refused(f'chat {m.chat} is "{chat.name}", not "{view.one_line(m.to, 48)}"')
        why = why_not(rules, chat)
        if why:
            raise Refused(why)
        item = Item(n, chat, what, reply_to=m.reply_to)
        if chat.kind != 'self':
            item.marks, item.seen = await self._marks(chat), self._read(chat, rules)
            if what in ('text', 'sticker', 'gif') and chat.kind == 'person' and m.first != (chat.top == 0):
                raise Refused('nobody has ever written in this chat: set "first": true' if chat.top == 0
                              else 'this is not the first message in this chat')
        if what in ('text', 'edit'):
            item.text = self._text(m.text, rules)
        elif what in ('sticker', 'gif'):
            item.ref = view.one_line(m.sticker or m.gif)
            try:
                item.document = await (self.account.sticker(m.sticker) if m.sticker else self.account.gif(m.gif))
            except Unknown as e:
                raise Refused(str(e)) from None
            number = str(item.document.id)
            shows = rules.shows(self.store.labels(), number)
            if shows is None:
                raise Refused(f'{item.ref} is not one that can be sent')
            if not self.store.has_looked(number):
                raise Refused(f'look at {item.ref} first')
            item.text = f'{self.account._emoji(item.document)} ({shows or item.ref})'.strip()
        elif what == 'reaction':
            item.text = m.reaction.strip()
            if not item.text or len(item.text) > 8 or any(c.isalnum() or c.isspace() for c in item.text):
                raise Refused('a reaction is a single emoji')
            if m.reply_to is None:
                raise Refused('a reaction needs reply_to, the message it goes on')
        elif await self.account.skipped(chat, item.seen[1]):
            item.text = ' (it has older unread messages that were never shown here)'
        about = m.edit if what == 'edit' else m.reply_to
        if about is not None:
            found = (await self.account.by_id(chat, [about])).get(about)
            if found is None:
                raise Refused(f'there is no message #{about} in this chat')
            item.reply_to, item.quoted, item.about = about, view.quoted(found), view.mark(found)
            if what == 'edit':
                self._editable(found)
        return item

    async def _marks(self, chat):
        """What the owner should know beyond the name: another chat looks the same, or they never wrote there. A stranger can
        copy a friend's name and picture, and then ask for something meant for the friend."""
        everybody = [*(await self.account.chats()).values(), *(await self.account.people()).values()]
        new = chat.kind == 'person' and not await self.account.has_written(chat)
        twin = any(c.id != chat.id and view.alike(c.name, chat.name) for c in everybody)
        return (*([f'@{chat.username}' if chat.username else f'{chat.kind} {chat.id}'] if new or twin else []),
                *(['you have never messaged them'] if new else []))

    def _read(self, chat, rules):
        """What was read of the chat here: (the newest message, the oldest one with nothing skipped in between)."""
        top, at, low = self.store.seen(chat.id) or (0, 0, 0)
        if self.now() - at > rules.limits['read_hours'] * 3600:
            raise Refused('read the chat first, then answer')
        return top, low

    def _text(self, text, rules):
        out = view.tidy(text)
        if out != view.clean(out):
            raise Refused('the text has invisible characters in it')
        if word := view.disguised(out):
            raise Refused(f'"{view.one_line(word, 40)}" has look-alike letters from another alphabet')
        if len(out.encode('utf-16-le')) // 2 > 4096:
            raise Refused('the text is longer than Telegram\'s limit of 4096 characters')
        for piece in rules.refuse:
            if piece in out:
                raise Refused(f'the owner never writes "{piece}"')
        return out

    def _editable(self, m):
        if not m.out:
            raise Refused(f'#{m.id} is not the owner\'s own message')
        if m.action is not None or m.fwd_from or view.media_kind(m) or not m.message:
            raise Refused(f'#{m.id} is not a text message that can be edited')
        age = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc) - m.date
        if age > datetime.timedelta(hours=47):
            raise Refused(f'#{m.id} is older than the two days Telegram allows for edits')

    def _over(self, items, rules):
        """The daily limits, and sending the same thing twice."""
        limits, wrong = rules.limits, []
        past = [e for e in self.store.logged().values() if e.get('state') in STARTED and e.get('what') != 'read']
        new = [i for i in items if i.what != 'read']
        if len(past) + len(new) > limits['day']:
            wrong.append(f'the daily limit is {limits["day"]} messages, and {len(past)} have been sent')
        firsts = sum(bool(e.get('first')) for e in past) + sum(self._is_first(i) for i in new)
        if firsts > limits['first_day']:
            wrong.append(f'more than {limits["first_day"]} first messages to new people in a day looks like spam')
        links = sum(bool(LINK.search(e.get('text', ''))) for e in past) + sum(bool(LINK.search(i.text)) for i in new)
        if links > limits['links_day']:
            wrong.append(f'more than {limits["links_day"]} messages with a link in a day looks like spam')
        same = {}
        for chat, text in ([(e['chat'], e.get('text', '')) for e in past if e.get('what') == 'text']
                           + [(i.chat.id, i.text) for i in new if i.what == 'text']):
            text = ' '.join(text.casefold().split())
            if len(text) > 20:
                same.setdefault(text, []).append(chat)
        for i in new:
            chats = same.get(' '.join(i.text.casefold().split()), []) if i.what == 'text' else []
            if chats.count(i.chat.id) > 1:
                wrong.append(f'message {i.n} ({i.chat.name}): the same text was already sent to this chat within a day')
            elif len(set(chats)) > limits['same_text']:
                wrong.append(f'message {i.n}: the same text to more than {limits["same_text"]} chats looks like spam')
        whole = [(i.chat.id, i.what, i.text, i.ref, i.reply_to) for i in items]
        for r in self.batches.values():
            if any(i.state in STARTED for i in r.items) and self.now() - r.made < 1800 \
                    and whole == [(i.chat.id, i.what, i.text, i.ref, i.reply_to) for i in r.items]:
                wrong.append(f'this exact batch is already being sent as {r.id}')
        return wrong

    @staticmethod
    def _is_first(item):
        return item.chat.kind == 'person' and item.chat.top == 0

    @staticmethod
    def key(messages):
        """A fingerprint of what a batch asks for, to find its form again."""
        return hashlib.sha256(json.dumps([m.model_dump() for m in messages]).encode()).hexdigest()

    def form(self, items, key):
        """(the question, the form) for the owner: a checkbox per message, all checked."""
        self.shown = {k: v for k, v in self.shown.items() if v[1] > self.now() - 86400}
        fields, (once, _) = {}, self.shown.setdefault(key, (secrets.token_hex(8), self.now()))
        for i in items:
            label = i.label()
            short = label if len(label) <= 240 else label[:200].rstrip() + '... (full text below)'
            fields[i.box(once)] = (bool, Field(True, title=short, description=label if short != label else None))
        many = f'these {len(items)} messages' if len(items) > 1 else 'this message'
        return (f'Send {many} from your Telegram account? Uncheck anything you don\'t want to send.',
                create_model('Messages', **fields))

    # after approval

    def answered(self, items, key, answer):
        """(what the owner checked, what no longer matches the form). The form is used up after this."""
        once, _ = self.shown.pop(key, (None, 0))
        if once is None:
            raise Refused('this form was already answered: one approval never sends twice')
        checked, boxes = answer.model_dump(exclude_unset=True), type(answer).model_fields
        return [i for i in items if checked.get(i.box(once)) is True], [i for i in items if i.box(once) not in boxes]

    def add(self, items):
        rid, number = self._time(self.now(), '%m%d-%H%M%S'), 1
        while rid in self.batches:
            number += 1
            rid = f'{rid.split("+")[0]}+{number}'
        found = Batch(rid, items, self.now())
        for i in items:
            self.store.log(batch=rid, n=i.n, chat=i.chat.id, to=i.chat.name, what=i.what, text=i.text, ref=i.ref,
                           reply_to=i.reply_to, first=self._is_first(i), state='queued')
        self.batches[rid] = found
        self.queue.put_nowait(found)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._work())
        return found

    def _end(self, r, item, state, why=''):
        item.state, item.why = state, why
        self.store.log(batch=r.id, n=item.n, state=state, why=why, id=item.id)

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
        """Seconds to wait before a message: longer between two chats, and longer for a longer text."""
        typing = min(8.0, 0.04 * len(item.text)) if item.what in ('text', 'edit') else 0
        if before is None:
            return typing / 2
        return typing + (self.between(1.5, 3.5) if before.chat.id == item.chat.id else self.between(4, 10))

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
            self._end(r, item, 'unknown', f'something went wrong while sending it ({type(e).__name__}): check the chat')
        elif item.state != 'sent':
            self._end(r, item, 'failed', f'something went wrong before it was sent ({type(e).__name__})')

    @staticmethod
    def _plain(e):
        name = type(e).__name__.removesuffix('Error')
        return {'ChatWriteForbidden': 'the owner is not allowed to write in this chat',
                'UserIsBlocked': 'this person has blocked the account',
                'UserPrivacyRestricted': 'this person\'s privacy settings do not allow it',
                'MessageNotModified': 'the new text is the same as the old one',
                'ReactionInvalid': 'this chat does not allow that reaction',
                'AllowPaymentRequired': 'this person only takes paid messages'}.get(name, f'Telegram refused it ({name})')

    async def _send(self, r, item):
        rules, chats = self.rules(), await self.account.chats()
        self.client.refused = frozenset(c.id for c in chats.values() if why_not(rules, c))      # the guard's own list
        chat = await self.account.again(chats.get(item.chat.id, item.chat))
        why = why_not(rules, chat) or await self._changed(r, item, chat)
        if why:
            return self._end(r, item, 'held', why)
        (seen, low), peer = item.seen, chat.peer
        skipped = await self.account.skipped(chat, low)
        if r.stopped:                                           # during a pause, or during the checks above
            return self._end(r, item, 'stopped', r.stopped)
        self._end(r, item, 'sending')
        with guard.sending():
            if item.what == 'text':
                item.id = (await self.client.send_message(peer, item.text, reply_to=item.reply_to, parse_mode=None)).id
            elif item.what == 'edit':
                item.id = (await self.client.edit_message(peer, item.reply_to, item.text, parse_mode=None)).id
            elif item.what in ('sticker', 'gif'):
                item.id = (await self.client.send_file(peer, item.document, reply_to=item.reply_to)).id
            elif item.what == 'reaction':
                await self.client(f.messages.SendReactionRequest(
                    peer, item.reply_to, reaction=[t.ReactionEmoji(item.text)]))
            elif seen:
                await self.client.send_read_acknowledge(peer, max_id=seen)
        self._end(r, item, 'sent', 'left unread: it has older messages that were never shown here' if skipped and item.what != 'read'
                  else '')
        with guard.sending():                                   # it was sent: nothing below may say otherwise
            try:
                if chat.kind != 'self' and item.what in ('text', 'sticker', 'gif', 'reaction') and seen and not skipped:
                    await self.client.send_read_acknowledge(peer, max_id=seen)
                await self.client(f.account.UpdateStatusRequest(offline=True))
            except Exception as e:
                print(f'batch {r.id}: message {item.n} was sent, but not the read mark after it ({type(e).__name__})',
                      flush=True)

    async def _changed(self, r, item, chat):
        """What changed since the owner approved it that they have to see first, or ''."""
        if self.now() - r.made > STALE:
            return 'the approval is more than an hour old'
        if rest := self._rest():
            return rest
        if item.reply_to:
            found = (await self.account.by_id(chat, [item.reply_to])).get(item.reply_to)
            if found is None or view.mark(found) != item.about:
                return f'the message it {"edits" if item.what == "edit" else "replies to"} was changed or deleted'
        if chat.kind != 'self' and item.what in ('text', 'sticker', 'gif'):
            ours = {e.get('id') for e in self.store.logged().values() if e.get('chat') == chat.id}
            theirs, own = await self.account.news(chat, item.seen[0], ours)
            if theirs and chat.kind == 'person':
                return f'{theirs} new message{"s" * (theirs > 1)} came in since the chat was read: read it again'
            if own:
                return 'the owner has written there in the meantime'
        return ''

    def stop(self, why='stopped on request'):
        """Hold back everything that has not been sent yet, and say how many messages that is."""
        left = 0
        for r in self.batches.values():
            if not r.done.is_set() and not r.stopped:
                r.stopped = why
                left += sum(i.state == 'queued' for i in r.items)
        return left

    async def idle(self, seconds):
        """Wait until nothing is being sent, for this many seconds at most."""
        try:
            async with asyncio.timeout(seconds):
                for r in list(self.batches.values()):
                    await r.done.wait()
        except TimeoutError:
            pass

    def end(self):
        """Stop the worker. A message still being sent after this is called unknown at the next start."""
        if self.task is not None:
            self.task.cancel()

    def _time(self, at, form='%a %d %b %H:%M'):
        rules = self.rules()
        return datetime.datetime.fromtimestamp(at, rules.tz if rules else None).strftime(form)

    def report(self, rid=None, hours=24):
        """What happened to the messages, according to the log."""
        lines, last = [], None
        for (found, n), e in self.store.logged(hours).items():
            if rid and found != rid:
                continue
            if found != last:
                lines.append(f'batch {found}')
                last = found
            what = {'text': '', 'read': 'mark as read'}.get(e.get('what'), e.get('what', ''))
            said = view.one_line(e.get('text', ''), 60)
            why = f' ({e["why"]})' if e.get('why') else ''
            lines.append(f'  {n}. {view.named(e.get("to", ""))}: {" ".join(x for x in (what, said, e.get("ref", "")) if x)} -> '
                         f'{e["state"]}{why}')
        return '\n'.join(lines) or 'nothing was sent in that time'
