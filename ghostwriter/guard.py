"""What the signed-in account is allowed to do: one list, checked at the point where every request leaves the library.

Telethon sends every request through TelegramClient._call (downloads and other data centers included; only the greeting of a
new connection bypasses it). So this is the one place that decides, no matter what the code above it asks for:

  reading   always: chats, messages, files, sticker packs, birthdays, the title behind a link, stories by number. Nothing on this
            list marks a chat as read, shows the account as online, or tells anybody anything. There is one exception, which
            account.py stays away from: opening somebody's story could count as viewing it, so _know() only asks for the owner's
            own and those they replied to or forwarded. (Telegram's own transcripts are not on the list: they count as playing.)
  sending   only inside `with sending():`, which only outbox.py uses: a message, a sticker, GIF, photo, or file, an album, an
            edit, a reaction, "read up to here", and going offline again. Never to a chat in `refused`, and not at all until that
            list is set. Taking back a scheduled message is allowed there too, whatever that list says: it sends nothing.
  deleting  only in there too, and only the one message that `with unsending(chat, number):` names, for everybody. Telegram's own
            request names no chat, just a number, so the chat is checked here.
  signing   only for the client that the login and logout commands use.

Everything else is refused here: joining, leaving, blocking, forwarding, calls, payments, settings, sessions, deleting chats.
"""
import contextlib
import contextvars

from telethon import TelegramClient, functions as f, types as t, utils

READING = frozenset((
    f.help.GetConfigRequest, f.help.GetCdnConfigRequest,
    f.updates.GetStateRequest, f.updates.GetDifferenceRequest, f.updates.GetChannelDifferenceRequest,
    f.users.GetUsersRequest, f.contacts.GetContactsRequest,
    f.messages.GetDialogsRequest, f.messages.GetPeerDialogsRequest, f.messages.GetHistoryRequest,
    f.messages.GetMessagesRequest, f.messages.SearchRequest, f.messages.SearchGlobalRequest,
    f.messages.GetChatsRequest, f.channels.GetChannelsRequest, f.channels.GetMessagesRequest,
    f.messages.GetAllStickersRequest, f.messages.GetStickerSetRequest, f.messages.GetSavedGifsRequest,
    f.account.GetNotifySettingsRequest,
    f.upload.GetFileRequest, f.upload.GetCdnFileRequest, f.upload.GetCdnFileHashesRequest,
    f.upload.GetFileHashesRequest, f.upload.ReuploadCdnFileRequest,
    f.auth.ExportAuthorizationRequest,          # a file stored in another of Telegram's data centers
    f.stories.GetStoriesByIDRequest, f.contacts.GetBirthdaysRequest, f.messages.GetWebPagePreviewRequest,
))
SENDING = frozenset((
    f.messages.SendMessageRequest, f.messages.SendMediaRequest, f.messages.SendMultiMediaRequest, f.messages.EditMessageRequest,
    f.messages.SendReactionRequest, f.messages.ReadHistoryRequest, f.channels.ReadHistoryRequest,
    f.messages.DeleteScheduledMessagesRequest, f.account.UpdateStatusRequest,
))
DELETING = frozenset((f.messages.DeleteMessagesRequest, f.channels.DeleteMessagesRequest))
SIGNING = frozenset((
    f.auth.SendCodeRequest, f.auth.ResendCodeRequest, f.auth.SignInRequest, f.account.GetPasswordRequest,
    f.auth.CheckPasswordRequest, f.auth.ExportLoginTokenRequest, f.auth.ImportLoginTokenRequest, f.auth.LogOutRequest,
))
WRAPPERS = (f.InvokeWithoutUpdatesRequest, f.InvokeWithLayerRequest, f.InvokeAfterMsgRequest, f.InvokeAfterMsgsRequest,
            f.InvokeWithTakeoutRequest, f.InvokeWithMessagesRangeRequest, f.InitConnectionRequest)
SELF = 'self'                                           # the account's own Saved Messages, as a peer

_sending = contextvars.ContextVar('sending', default=False)
_hurried = contextvars.ContextVar('hurried', default=False)
_unsending = contextvars.ContextVar('unsending', default=(None, None))
asking = contextvars.ContextVar('asking', default='')   # what the library is asking for: its own log names the wrapping alone


class NotAllowed(Exception):
    """The request is not on the list."""


@contextlib.contextmanager
def sending():
    token = _sending.set(True)
    try:
        yield
    finally:
        _sending.reset(token)


@contextlib.contextmanager
def unsending(chat, number):
    """In here this one message in this chat can be deleted, and no other."""
    token = _unsending.set((chat, number))
    try:
        yield
    finally:
        _unsending.reset(token)


@contextlib.contextmanager
def no_waiting():
    """In here a pause that Telegram asks for is an error right away: the outbox does the waiting, so a stop still works."""
    token = _hurried.set(True)
    try:
        yield
    finally:
        _hurried.reset(token)


def peer_id(peer):
    """A request's peer as the one number this program uses for a chat, SELF for Saved Messages, None for anything else."""
    if isinstance(peer, (t.InputPeerSelf, t.InputUserSelf)):
        return SELF
    try:
        return utils.get_peer_id(peer)
    except (TypeError, AttributeError):
        return None


def _deletes_in(request, chat):
    """The chat a deletion is about: the one it names, or, if it names none, the one it was announced for. Large groups and
    channels number their messages separately, so there the same number would be a message in some other chat."""
    if type(request) is f.channels.DeleteMessagesRequest:
        return peer_id(request.channel)
    large = isinstance(chat, int) and utils.resolve_id(chat)[1] is t.PeerChannel
    return None if large or request.revoke is not True else chat


def check(request, *, signing=False, refused=None):
    """Raise NotAllowed unless this request may be sent right now."""
    while isinstance(request, WRAPPERS):                # a request can be wrapped in others: the inner one counts
        request = request.query
    kind, name = type(request), type(request).__name__.removesuffix('Request')
    if kind in READING:
        return
    if signing and kind in SIGNING:
        return
    if kind not in SENDING | DELETING:
        raise NotAllowed(f'{name} is not something this server does')
    if not _sending.get():
        raise NotAllowed(f'{name} is only sent as part of an approved batch')
    if kind is f.account.UpdateStatusRequest:
        if request.offline is not True:
            raise NotAllowed('this server never shows the account as online')
        return
    if kind in DELETING:
        chat, number = _unsending.get()
        to = _deletes_in(request, chat)
        if number is None or to != chat or list(request.id) != [number]:
            raise NotAllowed('only the one message that was approved can be deleted, and only for everybody')
    else:
        to = peer_id(request.channel if kind is f.channels.ReadHistoryRequest else request.peer)
    if to is None:
        raise NotAllowed(f'{name} does not name a chat')
    if kind is f.messages.DeleteScheduledMessagesRequest:
        return
    if refused is None:
        raise NotAllowed('the list of chats that are never messaged was not loaded yet')
    if to in refused:
        raise NotAllowed('this chat is on the list of chats that are never messaged')


class Client(TelegramClient):
    """Telethon's client behind the list above."""
    signing = False
    refused = None

    @property
    def flood_sleep_threshold(self):
        """How long a pause the library simply waits out when Telegram asks for one, in seconds."""
        return 0 if _hurried.get() else self._flood_sleep_threshold

    @flood_sleep_threshold.setter
    def flood_sleep_threshold(self, seconds):
        self._flood_sleep_threshold = seconds or 0

    async def _call(self, sender, request, ordered=False, flood_sleep_threshold=None):
        for r in (request if utils.is_list_like(request) else (request,)):
            check(r, signing=self.signing, refused=self.refused)
            asking.set(type(r).__name__.removesuffix('Request'))
        return await super()._call(sender, request, ordered=ordered, flood_sleep_threshold=flood_sleep_threshold)
