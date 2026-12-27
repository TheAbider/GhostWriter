"""Reads the account: chats, messages, search, files, voice messages, stories, sticker packs. Never writes (guard.py enforces that)."""
import asyncio
import contextlib
import dataclasses
import datetime
import time

from telethon import errors, functions as f, types as t, utils

from . import speech, view
from .rules import words
from .worker import Failed

CACHE = 45                      # seconds to reuse the list of chats
CONTACTS = 600                  # the contacts
PACKS = 1200                    # sticker packs and stories: Telegram's permission to fetch a file expires
LISTS = 60                      # the list of packs and the saved GIFs
VIDEO_MOST = 48_000_000         # bytes to fetch of a video; a larger one only shows its cover
FILE_MOST = 20_000_000
HEAR_SECONDS = 60               # spent on voice messages in one call, newest first
HEAR_LONGEST = 180              # seconds of audio; a longer one is only transcribed when asked for
BACK_MOST = 1000                # messages to search for the owner's own in a one-on-one chat
ARCHIVE = 1                     # Telegram's number for that folder; the others are just views in its apps


class Unknown(Exception):
    """What was asked for doesn't exist, in words the reader can act on."""


@dataclasses.dataclass
class Chat:
    id: int
    name: str
    username: str
    kind: str                   # person, group, channel, bot, self, service
    peer: object                # Telegram's address for it
    gone: bool = False          # a deleted account
    contact: bool = False
    unread: int = 0
    marked: bool = False        # marked as unread manually
    mentions: int = 0
    read_to: int = 0            # the newest message the owner has read
    top: int = 0                # the newest message there is; 0 if nobody ever wrote
    wrote: bool = False         # the owner has written there, and somebody read it
    muted: bool = False
    archived: bool = False
    pinned: bool = False
    last: object = None

    @property
    def is_unread(self):
        return self.unread > 0 or self.marked


class Account:
    def __init__(self, client, store, clock=time.monotonic, sleep=asyncio.sleep):
        self.client, self.store, self.clock, self.sleep = client, store, clock, sleep
        self.me = None
        self.rules = None                       # set on every call (app.Hub.ready)
        self.broken = False                     # a message got stuck in this connection: a new one is needed
        self._chats, self._chats_at, self._default = {}, -1e9, {}
        self._contacts, self._contacts_at = {}, -1e9
        self._packs, self._lists, self._stories, self._heard, self._wrote = {}, {}, {}, {}, set()
        self._lock = asyncio.Lock()

    async def start(self):
        self.me = await self.client.get_me()
        return self.me

    # the list of chats

    def _kind(self, entity):
        if isinstance(entity, t.User):
            if entity.is_self:
                return 'self'
            if entity.id == 777000 or entity.support:
                return 'service'
            return 'bot' if entity.bot else 'person'
        if isinstance(entity, (t.Chat, t.ChatForbidden)):
            return 'group'
        if isinstance(entity, (t.Channel, t.ChannelForbidden)):
            return 'group' if getattr(entity, 'megagroup', False) else 'channel'
        return 'other'

    def _chat(self, entity):
        names = getattr(entity, 'usernames', None) or []
        return Chat(id=utils.get_peer_id(entity), name=view.name_of(entity), kind=self._kind(entity),
                    username=getattr(entity, 'username', None) or next((n.username for n in names if n.active), ''),
                    peer=utils.get_input_peer(entity), gone=bool(getattr(entity, 'deleted', False)),
                    contact=bool(getattr(entity, 'contact', False)))

    @staticmethod
    def _marks(chat, raw, archive=False):
        chat.unread, chat.mentions, chat.marked = raw.unread_count, raw.unread_mentions_count, bool(raw.unread_mark)
        chat.read_to, chat.top, chat.wrote = raw.read_inbox_max_id, raw.top_message, raw.read_outbox_max_id > 0
        chat.archived, chat.pinned = archive or raw.folder_id == 1, bool(raw.pinned)
        return chat

    async def _muted_by_default(self):
        """Whether chats of each kind are muted when they have no setting of their own."""
        out = {}
        for kind, peer in (('person', t.InputNotifyUsers()), ('group', t.InputNotifyChats()),
                           ('channel', t.InputNotifyBroadcasts())):
            out[kind] = self._is_muted((await self.client(f.account.GetNotifySettingsRequest(peer))).mute_until)
        return out

    @staticmethod
    def _is_muted(until):
        return until is not None and until > datetime.datetime.now(datetime.timezone.utc)

    async def _dialogs(self, folder, limit=None):
        """The chats of one folder, most recently active first."""
        async for d in self.client.iter_dialogs(limit, folder=folder, ignore_migrated=True):
            chat, raw = self._marks(self._chat(d.entity), d.dialog, folder == ARCHIVE), d.dialog
            until = raw.notify_settings.mute_until if raw.notify_settings else None
            kind = 'person' if chat.kind in ('bot', 'self', 'service') else chat.kind
            chat.muted = self._default.get(kind, False) if until is None else self._is_muted(until)
            chat.last = d.message
            yield chat

    async def chats(self, fresh=False):
        """{id: Chat} for every chat, including the archive."""
        async with self._lock:
            if self._chats and not fresh and self.clock() - self._chats_at < CACHE:
                return self._chats
            self._default = await self._muted_by_default()
            out = {c.id: c for folder in (0, ARCHIVE) for c in [c async for c in self._dialogs(folder)]}
            self._chats, self._chats_at = out, self.clock()
            return out

    async def latest(self):
        """{id: Chat} for the most recently active ones: a small request that can be repeated often."""
        return {c.id: c async for c in self._dialogs(0, 40)}

    async def again(self, chat):
        """The chat as it is right now: name, folder, and read marks (the list can be 45 seconds old)."""
        if chat.kind == 'self':
            return chat
        found = await self.client(f.messages.GetPeerDialogsRequest([t.InputDialogPeer(chat.peer)]))
        entity = next((e for e in (*found.users, *found.chats) if utils.get_peer_id(e) == chat.id), None)
        if entity is None or not found.dialogs:                 # nobody ever wrote there
            return chat
        return dataclasses.replace(self._marks(self._chat(entity), found.dialogs[0]), muted=chat.muted, last=chat.last)

    async def has_written(self, chat):
        """Whether the owner ever wrote to this chat."""
        if not chat.wrote and chat.top and chat.id not in self._wrote and await self._own(chat, 1):
            self._wrote.add(chat.id)
        return chat.wrote or chat.id in self._wrote

    async def people(self):
        """Contacts there is no chat with yet: {id: Chat}."""
        chats = await self.chats()
        if self.clock() - self._contacts_at > CONTACTS:
            found = await self.client(f.contacts.GetContactsRequest(hash=0))
            self._contacts = {u.id: self._chat(u) for u in getattr(found, 'users', []) if not u.is_self}
            self._contacts_at = self.clock()
        return {i: c for i, c in self._contacts.items() if i not in chats}

    def shown(self, chat):
        """Hidden chats, Telegram's own account, and the owner's Saved Messages are never listed or read."""
        return chat.kind not in ('self', 'service') and self.rules is not None \
            and not self.rules.is_hidden(chat.id, chat.name, chat.username)

    async def find(self, ref, fresh=False):
        """The one chat that a number, @username, or name refers to. "me" is Saved Messages, which can only be written to."""
        try:
            return await self._find(ref, fresh)
        except Unknown:
            if fresh or self.clock() - self._chats_at < 3:
                raise
            return await self._find(ref, True)                  # somebody may have just written for the first time

    async def _find(self, ref, fresh):
        chats = await self.chats(fresh)
        text = str(ref).strip()
        if text.casefold() in ('me', 'saved messages') or text == str(self.me.id):
            return Chat(id=self.me.id, name='Saved Messages', username='', kind='self', peer=t.InputPeerSelf())
        everybody = [c for c in (*chats.values(), *(await self.people()).values()) if self.shown(c)]
        if text.isascii() and text.removeprefix('-').isdigit():
            found = [c for c in everybody if c.id == int(text)]
        else:
            name = text.removeprefix('@').casefold()
            found = [c for c in everybody if c.username.casefold() == name] \
                or ([] if text.startswith('@') else [c for c in everybody if c.name.casefold() == name])
        if len(found) == 1:
            return found[0]
        if found:
            raise Unknown(f'{len(found)} chats are named "{text}": use the id. '
                          + '; '.join(f'{c.id} {c.kind}' for c in found[:10]))
        raise Unknown(f'there is no chat "{view.one_line(text)}" here: find_chat searches by name')

    async def lookup(self, text, most=25):
        wanted = words(text)
        everybody = [*(await self.chats()).values(), *(await self.people()).values()]
        return [c for c in everybody if self.shown(c)
                and all(any(h.startswith(w) for h in words(f'{c.name} {c.username}')) for w in wanted)][:most]

    # messages

    async def messages(self, chat, limit, before=0, mine=False):
        """The newest messages (or the ones before a given message), oldest first."""
        if mine:
            return (await self._own(chat, limit, offset_id=before))[::-1]
        return [m async for m in self.client.iter_messages(chat.peer, limit=limit, offset_id=before)][::-1]

    async def _own(self, chat, limit, **options):
        """The owner's own messages in a chat, newest first. Telegram can filter for them, but not in a one-on-one chat."""
        if chat.kind in ('group', 'channel'):
            return [m async for m in self.client.iter_messages(chat.peer, limit=limit, from_user='me', **options)]
        out = []
        async for m in self.client.iter_messages(chat.peer, limit=BACK_MOST, **options):
            out += [m] if m.out else []
            if len(out) == limit:
                break
        return out

    async def by_id(self, chat, ids):
        found = await self.client.get_messages(chat.peer, ids=list(ids))
        return {m.id: m for m in found if m is not None}

    async def lines(self, chat, messages, tz, until=0):
        """The messages as text: what each one replies to, what is said in it, and where the unread ones start. Voice messages
        are transcribed until this time (on our clock); transcripts made earlier are always included."""
        have, stories = {m.id: m for m in messages}, await self.stories(chat, messages, tz)
        await self._hear_some(messages, until)
        missing = [m.reply_to_msg_id for m in messages if m.reply_to_msg_id and m.reply_to_msg_id not in have]
        if missing:
            have |= await self.by_id(chat, sorted(set(missing))[-40:])
        out, marked = [], not chat.unread
        new = sum(not m.out and m.id > chat.read_to for m in messages)
        if new < chat.unread and messages and messages[-1].id >= chat.top:
            out.append(f'({chat.unread - new} older unread messages not shown: before={messages[0].id} shows them)')
        for m in messages:
            if not marked and not m.out and m.id > chat.read_to:
                out.append('---- unread from here ----')
                marked = True
            out.append(view.message(m, tz, self.me.id, have.get(m.reply_to_msg_id), stories.get(m.id, ''),
                                    self._heard.get(self._sound(m), '')))
        return out

    async def news(self, chat, since, ours=()):
        """What came into a chat after the message `since`: (how many from others, how many from the owner). In a group somebody
        is always writing, so only the owner's own messages count there."""
        options = {'from_user': 'me'} if chat.kind == 'group' else {}
        found = [m async for m in self.client.iter_messages(chat.peer, limit=20, min_id=since, **options)]
        found = [m for m in found if m.id not in ours and m.action is None]
        return sum(not m.out for m in found), sum(bool(m.out) for m in found)

    async def skipped(self, chat, low):
        """Whether the chat has unread messages older than `low`, the oldest one that was read here."""
        if not chat.unread or low <= chat.read_to + 1:
            return False
        return any([not m.out async for m in self.client.iter_messages(chat.peer, limit=20, offset_id=low, min_id=chat.read_to)])

    async def search(self, text, chat=None, mine=False, limit=30):
        if chat:
            return [(chat, m) for m in (await self._own(chat, limit, search=text) if mine else
                                        [m async for m in self.client.iter_messages(chat.peer, search=text, limit=limit)])]
        out = []
        async for m in self.client.iter_messages(None, search=text, limit=limit):
            if m.chat is None or not self.shown(where := self._chat(m.chat)):
                continue
            new = getattr(m.chat, 'migrated_to', None)          # a small group that was upgraded to a large one is hidden along with it
            if new and not self.shown((await self.chats()).get(utils.get_peer_id(new), where)):
                continue
            out.append((where, m))
        return out

    # voice messages and stories

    @staticmethod
    def _sound(m):
        """The key for a message's transcript: the file's own number, so a forwarded one is already known."""
        return m.document.id if m.document else (m.chat_id, m.id)

    async def hear(self, m, file=None):
        """What is said in a voice message or video, transcribed on this server (speech.py). Never by Telegram, which offers
        that too: the message would then count as played, and its sender can see that."""
        key = self._sound(m)
        if key not in self._heard:
            speech.must_be_here()
            said = await speech.ask(file or await self.client.download_media(m, file=bytes))
            self._heard[key] = said.replace('"', "'") or '(no words)'
        return self._heard[key]

    async def _hear_some(self, messages, until):
        """Transcribes the voice and video messages among these, newest first. If one fails, it just has no transcript."""
        for m in reversed(messages):
            if view.media_kind(m) in ('voice', 'round') and not view.once(m) and self._sound(m) not in self._heard \
                    and (m.file.duration or 0) <= HEAR_LONGEST and m.file.size <= VIDEO_MOST and self.clock() < until:
                with contextlib.suppress(Failed, errors.RPCError, TimeoutError):
                    async with asyncio.timeout(until - self.clock()):
                        await self.hear(m)

    async def _know(self, chat, messages):
        """Fetches the stories these messages are about, if they are not known yet: one request per person. Only the owner's
        own and those they replied to or forwarded themselves: any other could count as viewed by them."""
        wanted = {}
        for m in messages:
            whose, number = view.story_of(m) or (None, 0)
            pid = utils.get_peer_id(whose) if whose else 0
            if isinstance(getattr(m.media, 'story', None), t.StoryItem):
                self._stories[pid, number] = self.clock(), m.media.story        # it came with the message
            elif whose and (m.out or pid == self.me.id) and self.clock() - self._stories.get((pid, number), (-1e9,))[0] > PACKS:
                wanted.setdefault(pid, (whose, set()))[1].add(number)
        for pid, (whose, numbers) in wanted.items():
            try:
                peer = t.InputPeerSelf() if pid == self.me.id else chat.peer if pid == chat.id \
                    else await self.client.get_input_entity(whose)
                found = (await self.client(f.stories.GetStoriesByIDRequest(peer, sorted(numbers)))).stories
            except (ValueError, errors.BadRequestError):        # somebody this account has never met
                found = []
            have = {item.id: item for item in found}
            self._stories |= {(pid, n): (self.clock(), have.get(n)) for n in numbers}

    async def story(self, chat, m):
        """The story a message replies to or shares; None if it is gone, False if it must not be opened (_know)."""
        await self._know(chat, [m])
        whose, number = view.story_of(m)
        return self._stories.get((utils.get_peer_id(whose), number), (0, False))[1]

    async def stories(self, chat, messages, tz):
        """{message number: the story it is about, in words}."""
        await self._know(chat, messages)
        out = {}
        for m in messages:
            if found := view.story_of(m):
                pid = utils.get_peer_id(found[0])
                whose = "the owner's" if pid == self.me.id else 'their own' if pid == m.sender_id \
                    else f"{view.named(chat.name)}'s" if pid == chat.id else "somebody's"
                out[m.id] = view.story(self._stories.get((pid, found[1]), (0, False))[1], whose, tz)
        return out

    # files

    async def picture(self, m, chat=None):
        """(what to do with it, its bytes, a remark) for one message; bytes are None if there is nothing to show."""
        kind = view.media_kind(m)
        if not kind and chat is not None and view.story_of(m):
            return await self.story_picture(await self.story(chat, m))
        if view.once(m):
            return None, None, 'it can only be viewed once, so only the owner can open it'
        if kind in ('photo', 'image') and (m.file.size or 0) <= FILE_MOST:
            return 'image', await self.client.download_media(m, file=bytes), ''
        if kind == 'sticker':
            return await self.sticker_picture(m.document)
        if kind in ('gif', 'round', 'video'):
            if (m.file.size or 0) <= VIDEO_MOST:
                return 'frames', await self.client.download_media(m, file=bytes), ''
            cover = await self._cover(m)
            return 'image', cover, 'too large to fetch: only its cover'
        if kind == 'file' or kind == 'audio':
            cover = await self._cover(m)
            return 'image', cover, 'only the cover of the file' if cover else ''
        if kind == 'voice':
            return None, None, '' if (m.file.size or 0) <= VIDEO_MOST else 'too large to fetch'
        if m.web_preview and getattr(m.web_preview, 'photo', None):
            return 'image', await self.client.download_media(m.web_preview.photo, file=bytes), 'the picture from the link'
        return None, None, 'this message has no picture'

    async def story_picture(self, item):
        media = getattr(item, 'media', None)
        if isinstance(media, t.MessageMediaPhoto) and media.photo:
            return 'image', await self.client.download_media(media.photo, file=bytes), 'the story'
        document = getattr(media, 'document', None)
        if isinstance(document, t.Document) and document.size <= VIDEO_MOST:
            return 'frames', await self.client.download_media(document, file=bytes), 'the story'
        if isinstance(document, t.Document) and document.thumbs:
            return 'image', await self.client.download_media(document, file=bytes, thumb=-1), 'the cover of the story'
        return None, None, 'a story that is not opened here: it could count as viewed' if item is False else 'the story is gone'

    async def _cover(self, m):
        if not getattr(m.document, 'thumbs', None):
            return None
        return await self.client.download_media(m, file=bytes, thumb=-1)

    async def sticker_picture(self, document):
        """An animated sticker is drawn from its still cover (the animated formats would need a player)."""
        if document.size > FILE_MOST:                           # no real sticker is this large
            return None, None, 'too large for a sticker'
        if document.mime_type == 'image/webp':
            return 'image', await self.client.download_media(document, file=bytes), ''
        if document.mime_type == 'video/webm':
            return 'first', await self.client.download_media(document, file=bytes), 'animated; this is its first frame'
        if document.thumbs:
            return 'image', await self.client.download_media(document, file=bytes, thumb=-1), 'animated; this is its cover'
        return None, None, 'an animated sticker without a cover'

    # stickers and GIFs

    async def packs(self):
        """The owner's sticker packs, in their own order: [StickerSet]."""
        return list(getattr(await self._list(f.messages.GetAllStickersRequest), 'sets', []))

    async def _list(self, request, fresh=False):
        """The answer to a request without parameters, fetched at most once a minute."""
        at, found = self._lists.get(request, (-1e9, None))
        if fresh or self.clock() - at > LISTS:
            found = await self.client(request(hash=0))
            self._lists[request] = self.clock(), found
        return found

    async def _of(self, pack):
        """[(ref, emoji, document)] of one pack, numbered from 1 in Telegram's order."""
        at, stickers = self._packs.get(pack.id, (-1e9, []))
        if self.clock() - at > PACKS:
            found = await self.client(f.messages.GetStickerSetRequest(
                t.InputStickerSetID(pack.id, pack.access_hash), hash=0))
            stickers = [(f'{pack.short_name}/{n}', self._emoji(d), d) for n, d in enumerate(found.documents, 1)]
            self._packs[pack.id] = self.clock(), stickers
        return stickers

    async def pack(self, short_name):
        for pack in await self.packs():
            if pack.short_name.casefold() == short_name.casefold():
                return await self._of(pack)
        raise Unknown(f'"{view.one_line(short_name)}" is not one of the owner\'s sticker packs')

    async def all_packs(self):
        """The stickers of every pack. The first call asks Telegram once per pack."""
        return [s for pack in await self.packs() for s in await self._of(pack)]

    @staticmethod
    def _emoji(document):
        return next((a.alt for a in document.attributes if isinstance(a, t.DocumentAttributeSticker)), '')

    async def sticker(self, ref):
        """The document that "pack/3" refers to."""
        pack, _, number = ref.rpartition('/')
        if not pack or not number.isdigit():
            raise Unknown(f'a sticker is written as "pack/number", not "{view.one_line(ref)}"')
        for found, _, document in await self.pack(pack):
            if found.casefold() == f'{pack}/{int(number)}'.casefold():
                return document
        raise Unknown(f'there is no sticker {view.one_line(ref)}')

    async def gifs(self, fresh=False):
        """The owner's saved GIFs: {ref: document}. The ref is Telegram's own number, so it stays valid."""
        found = await self._list(f.messages.GetSavedGifsRequest, fresh)
        return {f'gif/{d.id}': d for d in getattr(found, 'gifs', []) if isinstance(d, t.Document)}

    async def gif(self, ref):
        found = (await self.gifs()).get(ref) or (await self.gifs(fresh=True)).get(ref)      # it may have just been saved
        if found is None:
            raise Unknown(f'{view.one_line(ref)} is not among the saved GIFs')
        return found
