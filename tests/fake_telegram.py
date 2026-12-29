"""The other side for the tests: a small fake Telegram that answers the library's requests and records every one of them.

It sits below guard.Client, so the real library and the real guard run in every test, and `got` holds exactly what would
have been sent. Requests and answers are packed and unpacked as they would be on the network, so a wrong type fails here too.
No network, no account.
"""
import datetime
import inspect
import types as pytypes
import zlib

from telethon import TelegramClient, errors, functions as f, types as t, utils
from telethon.extensions import BinaryReader
from telethon.password import check_prime_and_good
from telethon.sessions import MemorySession
from telethon.tl import TLObject, types as tl

from ghostwriter import guard

REAL_CALL = TelegramClient._call                # the library's own, for the one test that watches the network
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 27, 3, 0, tzinfo=UTC)
FOREVER = datetime.datetime(2038, 1, 1, tzinfo=UTC)
ME = 1000


def person(i, first, last=None, username=None, **more):
    return t.User(id=i, access_hash=i * 7, first_name=first, last_name=last, username=username, **more)


def group(i, title, **more):
    return t.Channel(id=i, title=title, photo=t.ChatPhotoEmpty(), date=NOW, megagroup=more.pop('megagroup', True),
                     access_hash=i * 7, **more)


def document(i, mime='image/webp', name=None, size=1000, attributes=(), thumbs=()):
    extra = [t.DocumentAttributeFilename(name)] if name else []
    return t.Document(id=i, access_hash=i, file_reference=b'x', date=NOW, mime_type=mime, size=size, dc_id=2,
                      attributes=[*attributes, *extra], thumbs=list(thumbs) or None)


def sticker(i, emoji='\U0001f602', mime='image/webp', **more):
    return document(i, mime, attributes=[t.DocumentAttributeSticker(emoji, t.InputStickerSetEmpty())], **more)


class Telegram:
    def __init__(self):
        self.got, self.wrong, self.files = [], [], {}
        self.entities, self.rows, self.history = {}, {}, {}
        self.contacts, self.packs, self.gifs, self.stories = [], {}, [], {}
        self.muted_default = {}
        self.born = {}                          # {person: (day, month) or (day, month, year)}
        self.pages = {}                         # {link: [its title, or None while Telegram is still fetching the page]}
        self.later, self.waits = {}, 0          # the scheduled messages of each chat, with numbers of their own
        self.last = 5000
        self.authorized = True
        self.me = person(ME, 'Owner', username='owner', is_self=True)
        self.entities[ME] = self.me

    # setting up the chats

    def add(self, entity, messages=(), unread=0, archived=False, muted=None, read_to=None, marked=False, pinned=False,
            mentions=0, known=True):
        """A chat with its messages, each a text or a dict of fields; `known`: somebody there has read the owner's messages, all of
        them or up to this number."""
        pid = utils.get_peer_id(entity)
        self.entities[pid] = entity
        self.history[pid] = []
        for m in messages:
            self.say(pid, **m) if isinstance(m, dict) else self.say(pid, m)
        top = self.history[pid][-1].id if self.history[pid] else 0
        until = None if muted is None else FOREVER if muted else datetime.datetime(1970, 1, 1, tzinfo=UTC)
        found = [m.id for m in self.history[pid] if not m.out]
        self.rows[pid] = pytypes.SimpleNamespace(unread=unread, archived=archived, until=until, marked=marked, pinned=pinned,
                                                 mentions=mentions, known=known,
                                                 read_to=read_to if read_to is not None else
                                                 (found[-unread - 1] if len(found) > unread else 0) if unread else top)
        return pid

    def say(self, pid, text='', out=False, who=None, minutes=None, **more):
        """A new message in a chat, from the other side unless `out`."""
        self.last += 1
        entity = self.entities[pid]
        if who is None and not isinstance(entity, t.User):
            who = ME if out else next((i for i, e in self.entities.items() if isinstance(e, t.User) and i != ME), None)
        date = more.pop('date', NOW - datetime.timedelta(minutes=600 - (self.last - 5000) if minutes is None else minutes))
        m = t.Message(id=self.last, peer_id=utils.get_peer(pid), date=date, message=text, out=out,
                      from_id=t.PeerUser(who) if who else None, **more)
        self.history[pid].append(m)
        return m

    def due(self, pid):
        """The time of what is scheduled in a chat has come: it is sent, and gets a new number."""
        return [self.say(pid, m.message, out=True, date=m.date, from_scheduled=True) for m in self.later.pop(pid, [])]

    # the connection

    def client(self, cls):
        c = cls(MemorySession(), 1, '0' * 32, receive_updates=False, flood_sleep_threshold=0)
        c.fake = self
        return c

    async def call(self, client, request):
        many = utils.is_list_like(request)
        out = []
        for r in request if many else [request]:
            await r.resolve(client, utils)
            self.got.append(r)
            name = type(r).__name__
            if not self.authorized and type(r) not in guard.SIGNING:
                raise errors.AuthKeyUnregisteredError(r)
            if self.wrong and self.wrong[0][0] == name:
                e = self.wrong.pop(0)[1]                        # None: this one still works
                if e is not None:
                    raise e(r) if isinstance(e, type) and issubclass(e, errors.RPCError) else e
            bytes(r)
            result = getattr(self, name)(r)
            if inspect.isawaitable(result):
                result = await result
            if isinstance(result, TLObject):
                result = BinaryReader(bytes(result)).tgread_object()
            elif isinstance(result, list):
                result = [BinaryReader(bytes(x)).tgread_object() for x in result]
            client.session.process_entities(result)
            out.append(result)
        return out if many else out[0]

    def names(self):
        return [type(r).__name__.removesuffix('Request') for r in self.got]

    def everybody(self):
        people = [e for e in self.entities.values() if isinstance(e, t.User)]
        return dict(users=people, chats=[e for e in self.entities.values() if not isinstance(e, t.User)])

    def pid(self, peer):
        return ME if isinstance(peer, t.InputPeerSelf) else utils.get_peer_id(peer)

    # reading

    def GetUsersRequest(self, r):
        return [self.me] if self.authorized else []

    def GetStateRequest(self, r):
        return tl.updates.State(1, 1, NOW, 1, 0)

    def GetDifferenceRequest(self, r):
        return tl.updates.DifferenceEmpty(NOW, 0)

    def GetNotifySettingsRequest(self, r):
        return t.PeerNotifySettings(mute_until=self.muted_default.get(type(r.peer).__name__))

    def GetContactsRequest(self, r):
        return tl.contacts.Contacts([], 0, self.contacts)

    def _dialogs(self, pids):
        dialogs, messages = [], []
        for pid in pids:
            x, found = self.rows[pid], self.history[pid]
            top = found[-1].id if found else 0
            dialogs.append(t.Dialog(utils.get_peer(pid), top, x.read_to, top * x.known if isinstance(x.known, bool) else x.known,
                                    x.unread, x.mentions,
                                    0, 0, t.PeerNotifySettings(mute_until=x.until), pinned=x.pinned,
                                    unread_mark=x.marked, folder_id=1 if x.archived else 0 if x.pinned else None))
            messages += found[-1:]
        return dict(dialogs=dialogs, messages=messages, **self.everybody())

    def GetDialogsRequest(self, r):
        """Like the real one: the answer for the archive includes the pinned chats of the main list, without a folder."""
        return tl.messages.Dialogs(**self._dialogs([p for p, x in self.rows.items() if x.archived == bool(r.folder_id) or r.folder_id and x.pinned]))

    def GetPeerDialogsRequest(self, r):
        return tl.messages.PeerDialogs(**self._dialogs([p for p in (self.pid(x.peer) for x in r.peers) if p in self.rows]),
                                       state=tl.updates.State(1, 1, NOW, 1, 0))

    def GetStoriesByIDRequest(self, r):
        return tl.stories.Stories(1, [s for s in self.stories.get(self.pid(r.peer), []) if s.id in r.id], **self.everybody())

    def GetBirthdaysRequest(self, r):
        """Like the real one, the birthdays around today: the test sets the days."""
        return tl.contacts.ContactBirthdays([t.ContactBirthday(i, t.Birthday(*day)) for i, day in self.born.items()],
                                            [self.entities[i] for i in self.born])

    def GetWebPagePreviewRequest(self, r):
        titles = self.pages.get(r.message, [''])
        title = titles.pop(0) if len(titles) > 1 else titles[0]
        return tl.messages.WebPagePreview(t.MessageMediaWebPage(
            t.WebPagePending(1, NOW) if title is None else t.WebPage(1, r.message, r.message, 0, title=title) if title
            else t.WebPageEmpty(1)), [], [])

    @staticmethod
    def _before(r, found):
        """The ones before a message number, or if none was given, up to a time."""
        until = getattr(r, 'offset_date', None) or getattr(r, 'max_date', None)
        return [m for m in found if (m.id < r.offset_id if r.offset_id else not until or m.date <= until)]

    def _messages(self, found, limit=None):
        """A page of them, marked as a slice if there are more."""
        if limit and len(found) > limit:
            return tl.messages.MessagesSlice(len(found), found[:limit], topics=[], **self.everybody())
        return tl.messages.Messages(found, topics=[], **self.everybody())

    def GetHistoryRequest(self, r):
        return self._messages(self._before(r, reversed(self.history.get(self.pid(r.peer), []))), r.limit)

    def SearchRequest(self, r):
        """`from_id` only works in groups: in a one-on-one chat Telegram ignores it."""
        pid = self.pid(r.peer)
        found = [m for m in reversed(self.history.get(pid, [])) if r.q.lower() in (m.message or '').lower()
                 and (r.from_id is None or pid > 0 or m.out)]
        return self._messages(self._before(r, found), r.limit)

    def SearchGlobalRequest(self, r):
        found = [m for h in self.history.values() for m in h if r.q.lower() in (m.message or '').lower()]
        return self._messages(self._before(r, sorted(found, key=lambda m: -m.id))[:r.limit])

    def _by_id(self, ids, pid=None):
        have = {m.id: m for p, h in self.history.items() for m in h if pid in (None, p)}
        return self._messages([have.get(i.id) or t.MessageEmpty(id=i.id, peer_id=None) for i in ids])

    def GetMessagesRequest(self, r):
        return self._by_id(r.id, utils.get_peer_id(r.channel) if hasattr(r, 'channel') else None)

    def _set(self, n):
        """A pack without its stickers; its checksum changes with them."""
        key, docs = list(self.packs.items())[n - 1]
        return t.StickerSet(n, n, key.title(), key, len(docs), zlib.crc32(repr([d.id for d in docs]).encode()) >> 1)

    def GetAllStickersRequest(self, r):
        return tl.messages.AllStickers(0, [self._set(n) for n in range(1, len(self.packs) + 1)])

    def GetStickerSetRequest(self, r):
        found = self._set(r.stickerset.id)
        return tl.messages.StickerSet(found, [], [], self.packs[found.short_name])

    def GetSavedGifsRequest(self, r):
        return tl.messages.SavedGifs(0, self.gifs)

    def GetFileRequest(self, r):
        whole = self.files.get(r.location.id, b'picture')
        return tl.upload.File(tl.storage.FileJpeg(), 0, whole[r.offset:r.offset + r.limit])

    # writing

    def _new(self, r, *parts):
        """What is sent, each part as (its random number, its text), or scheduled if it has a time."""
        pid, to, news = self.pid(r.peer), r.reply_to, []
        self.entities.setdefault(pid, self.me)
        self.history.setdefault(pid, [])
        for number, text in parts:
            if r.schedule_date:
                self.waits += 1
                m = t.Message(id=self.waits, peer_id=utils.get_peer(pid), date=r.schedule_date, message=text, out=True)
                self.later.setdefault(pid, []).append(m)
                news += [t.UpdateMessageID(m.id, number), t.UpdateNewScheduledMessage(m)]
                continue
            m = self.say(pid, text, out=True, reply_to=to and t.MessageReplyHeader(reply_to_msg_id=to.reply_to_msg_id))
            kind = t.UpdateNewChannelMessage if isinstance(m.peer_id, t.PeerChannel) else t.UpdateNewMessage
            news += [t.UpdateMessageID(m.id, number), kind(m, 1, 1)]
        return t.Updates(news, date=NOW, seq=1, **self.everybody())

    def SendMessageRequest(self, r):
        found = self._new(r, (r.random_id, r.message))
        if isinstance(r.peer, (t.InputPeerUser, t.InputPeerSelf)) and not r.schedule_date:
            return t.UpdateShortSentMessage(id=self.last, pts=1, pts_count=1, date=NOW, out=True)   # Telegram's short form for a person
        return found

    def SendMediaRequest(self, r):
        return self._new(r, (r.random_id, r.message))

    def SendMultiMediaRequest(self, r):
        return self._new(r, *((x.random_id, x.message) for x in r.multi_media))

    def DeleteScheduledMessagesRequest(self, r):
        pid = self.pid(r.peer)
        have = self.later.get(pid, [])
        if not {m.id for m in have} & set(r.id):
            raise errors.MessageIdInvalidError(r)
        self.later[pid] = [m for m in have if m.id not in r.id]
        return t.Updates([t.UpdateDeleteScheduledMessages(utils.get_peer(pid), r.id)], [], [], NOW, 1)

    def DeleteMessagesRequest(self, r):
        """Both kinds: a large group numbers its messages separately, all other chats share one count and are not named."""
        large = isinstance(getattr(r, 'channel', None), t.InputChannel) and utils.get_peer_id(r.channel)
        gone = 0
        for pid, found in self.history.items():
            if pid == large or not large and pid > -1000000000000:
                left = [m for m in found if m.id not in r.id]
                gone, found[:] = gone + len(found) - len(left), left
        return tl.messages.AffectedMessages(1, gone)

    def EditMessageRequest(self, r):
        m = next(m for m in self.history[self.pid(r.peer)] if m.id == r.id)
        m.message = r.message
        kind = t.UpdateEditChannelMessage if isinstance(m.peer_id, t.PeerChannel) else t.UpdateEditMessage
        return t.Updates([kind(m, 1, 1)], date=NOW, seq=1, **self.everybody())

    def SendReactionRequest(self, r):
        return t.Updates([], [], [], NOW, 1)

    def ReadHistoryRequest(self, r):
        return True if hasattr(r, 'channel') else tl.messages.AffectedMessages(1, 1)

    def UpdateStatusRequest(self, r):
        return True

    # signing in

    code, password = '12345', None              # with a password set, the first attempt is rejected

    def SendCodeRequest(self, r):
        return tl.auth.SentCode(tl.auth.SentCodeTypeApp(5), 'hash')

    def SignInRequest(self, r):
        if r.phone_code != self.code:
            raise errors.PhoneCodeInvalidError(r)
        if self.password:
            raise errors.SessionPasswordNeededError(r)
        self.authorized = True
        return tl.auth.Authorization(self.me)

    def GetPasswordRequest(self, r):
        prime = next(c for c in check_prime_and_good.__code__.co_consts if isinstance(c, (tuple, bytes)) and len(c) == 256)
        return tl.account.Password(
            t.PasswordKdfAlgoUnknown(), t.SecurePasswordKdfAlgoUnknown(), b'x', has_password=True, srp_B=b'\x05' * 256, srp_id=1,
            current_algo=t.PasswordKdfAlgoSHA256SHA256PBKDF2HMACSHA512iter100000SHA256ModPow(b'1' * 8, b'2' * 16, 3, bytes(prime)))

    def CheckPasswordRequest(self, r):
        if self.password:
            self.password = None
            raise errors.PasswordHashInvalidError(r)
        self.authorized = True
        return tl.auth.Authorization(self.me)

    def LogOutRequest(self, r):
        self.authorized = False
        return tl.auth.LoggedOut()


async def _call(self, sender, request, ordered=False, flood_sleep_threshold=None):
    return await self.fake.call(self, request)


TelegramClient._call = _call
