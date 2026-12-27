"""The other side for the tests: a small fake Telegram that answers the library's requests and records every one of them.

It sits below guard.Client, so the real library and the real guard run in every test, and `got` holds exactly what would
have been sent. Requests and answers are packed and unpacked as they would be on the network, so a wrong type fails here too.
No network, no account.
"""
import datetime
import inspect
import types as pytypes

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
        self.last = 5000
        self.authorized = True
        self.me = person(ME, 'Owner', username='owner', is_self=True)
        self.entities[ME] = self.me

    # setting up the chats

    def add(self, entity, messages=(), unread=0, archived=False, muted=None, read_to=None, marked=False, pinned=False,
            mentions=0, known=True):
        """A chat with its messages, each a text or a dict of fields; `known`: somebody there has read the owner's messages."""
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
                e = self.wrong.pop(0)[1]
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
            dialogs.append(t.Dialog(utils.get_peer(pid), found[-1].id if found else 0, x.read_to, int(x.known), x.unread, x.mentions,
                                    0, 0, t.PeerNotifySettings(mute_until=x.until), pinned=x.pinned,
                                    unread_mark=x.marked, folder_id=1 if x.archived else None))
            messages += found[-1:]
        return dict(dialogs=dialogs, messages=messages, **self.everybody())

    def GetDialogsRequest(self, r):
        return tl.messages.Dialogs(**self._dialogs([p for p, x in self.rows.items() if x.archived == bool(r.folder_id)]))

    def GetPeerDialogsRequest(self, r):
        return tl.messages.PeerDialogs(**self._dialogs([p for p in (self.pid(x.peer) for x in r.peers) if p in self.rows]),
                                       state=tl.updates.State(1, 1, NOW, 1, 0))

    def GetStoriesByIDRequest(self, r):
        return tl.stories.Stories(1, [s for s in self.stories.get(self.pid(r.peer), []) if s.id in r.id], **self.everybody())

    def _messages(self, found, limit=None):
        """A page of them, marked as a slice if there are more."""
        if limit and len(found) > limit:
            return tl.messages.MessagesSlice(len(found), found[:limit], topics=[], **self.everybody())
        return tl.messages.Messages(found, topics=[], **self.everybody())

    def GetHistoryRequest(self, r):
        found = [m for m in reversed(self.history.get(self.pid(r.peer), [])) if not r.offset_id or m.id < r.offset_id]
        return self._messages(found, r.limit)

    def SearchRequest(self, r):
        """`from_id` only works in groups: in a one-on-one chat Telegram ignores it."""
        pid = self.pid(r.peer)
        found = [m for m in reversed(self.history.get(pid, [])) if r.q.lower() in (m.message or '').lower()
                 and (r.from_id is None or pid > 0 or m.out) and (not r.offset_id or m.id < r.offset_id)]
        return self._messages(found, r.limit)

    def SearchGlobalRequest(self, r):
        found = [m for h in self.history.values() for m in h if r.q.lower() in (m.message or '').lower()]
        return self._messages(sorted(found, key=lambda m: -m.id)[:r.limit])

    def _by_id(self, ids, pid=None):
        have = {m.id: m for p, h in self.history.items() for m in h if pid in (None, p)}
        return self._messages([have.get(i.id) or t.MessageEmpty(id=i.id, peer_id=None) for i in ids])

    def GetMessagesRequest(self, r):
        return self._by_id(r.id, utils.get_peer_id(r.channel) if hasattr(r, 'channel') else None)

    def GetAllStickersRequest(self, r):
        return tl.messages.AllStickers(0, [t.StickerSet(n, n, k.title(), k, len(d), 0)
                                           for n, (k, d) in enumerate(self.packs.items(), 1)])

    def GetStickerSetRequest(self, r):
        key = list(self.packs)[r.stickerset.id - 1]
        return tl.messages.StickerSet(t.StickerSet(r.stickerset.id, 1, key, key, 1, 0), [], [], self.packs[key])

    def GetSavedGifsRequest(self, r):
        return tl.messages.SavedGifs(0, self.gifs)

    def GetFileRequest(self, r):
        whole = self.files.get(r.location.id, b'picture')
        return tl.upload.File(tl.storage.FileJpeg(), 0, whole[r.offset:r.offset + r.limit])

    # writing

    def _new(self, r, **more):
        pid = self.pid(r.peer)
        self.entities.setdefault(pid, self.me)
        self.history.setdefault(pid, [])
        m = self.say(pid, out=True, **more)
        kind = t.UpdateNewChannelMessage if isinstance(m.peer_id, t.PeerChannel) else t.UpdateNewMessage
        return t.Updates([t.UpdateMessageID(m.id, r.random_id), kind(m, 1, 1)], date=NOW, seq=1, **self.everybody())

    def SendMessageRequest(self, r):
        found = self._new(r, text=r.message, reply_to=t.MessageReplyHeader(reply_to_msg_id=r.reply_to.reply_to_msg_id)
                          if r.reply_to else None)
        if isinstance(r.peer, (t.InputPeerUser, t.InputPeerSelf)):          # the short form Telegram uses for a person
            return t.UpdateShortSentMessage(id=self.last, pts=1, pts_count=1, date=NOW, out=True)
        return found

    def SendMediaRequest(self, r):
        return self._new(r, text=r.message)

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
