#!/usr/bin/env python3
"""Tests the tests: every entry here breaks one property of the code, and the check named next to it has to fail (a failure
elsewhere doesn't count). Run it where checks.py runs, once that passes:

  python tests/breaks.py [-j N] [--part K/N] [part of a name...]

killed: the check noticed. SURVIVED: it passed anyway. BROKEN: the text to change is not in the file exactly once, or there is
no check with that name.
"""
import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# names of checks that are used more than once
HIDDEN = 'login codes, hidden chats, and Saved Messages are never listed, read, searched, or found'
KNOWN = 'guard: out of all Telegram requests 29 can read, 9 can send, 2 can delete one message, 8 can sign in, and every other one is refused'
ONE_ALONE = 'guard: a message is only deleted if it was announced together with its chat, alone, for everybody, and never in a refused chat'
GUARD = 'guard: nothing is sent outside an approved batch, to a refused chat, without a chat, or before the refused list is set'
DOOR = 'remote access: only the owner\'s own token for this app, and only while it is valid'
PAST = 'after a message the chat is marked as read up to what was read here, and the account goes offline'
BROKE = 'the connection breaks while a message is being sent: its state is unknown, and it is not sent again'
HTTP = 'the whole server over HTTP: signed in, a batch through remote access, a clean stop, no names in its output'
LOGIN = 'login: asks for everything, shows no secrets, keeps the login private, and the running server picks it up right away'
REPLACED = 'login: one that was ended on the phone is replaced, and without a connection to Telegram nothing is saved'
AS_ASKED = 'stickers, GIFs, reactions, edits, replies, and read marks are sent as requested'
WORKER = 'media worker: broken files, too many pixels, and bad requests get an answer, and the next one still works'
RESTART = 'after a restart nothing is sent by itself, and a message that was interrupted is reported as unknown'
ON_ITS_WAY = 'a rules file that breaks while a batch is being sent stops the rest of it'
UNSEEN = 'invisible characters are removed wherever they hide, and combined emoji stay in one piece'
AS_THEY_ARE = 'accents, other languages, and emoji are sent unchanged, and odd spaces become normal ones'
STRETCH = 'what was read of a chat: adjoining pages are one range, a gap starts a new one'
KEPT = 'the log: the last eight days stay in memory, the file keeps everything'
STRANGER = 'the form says if the owner has never messaged somebody; if that is unclear, Telegram is asked once'
HEARD = 'voice and video messages are transcribed on this server, each file only once, even if it was forwarded'
NEWEST = 'voice messages are transcribed newest first, for up to a minute per call; long ones only when asked for, view-once ones never'
UNHEARD = 'a voice message that can\'t be transcribed just has no transcript, and look says why'
NOT_YET = 'a voice message the owner has not played yet is transcribed and marked as such, and Telegram never finds out'
IN_VIDEOS = 'look transcribes videos too and fetches them only once; GIFs have no sound, and videos that are too large only show their cover'
HANGS = 'a worker that hangs on a voice message doesn\'t block reading'
EAR = 'speech worker: the audio of a voice message or video reaches the model unchanged, and files that can\'t be opened are reported'
QUARTER = 'very long audio: the first 15 minutes are transcribed part by part, and the text says that it goes on'
QUIET = 'long audio is cut where it is quiet, not in a gap inside a word, and nothing is lost'
NOBODY = 'if nobody is waiting for the transcript anymore, the rest of the audio is skipped'
PIECES = 'model: each piece continues from the last one and its state, a blank changes nothing, and step sizes are respected'
TEN = 'model: at most ten pieces per step, and very short audio is padded to a second'
ENDED = 'a process that takes too long with a file is killed, and one that wants too much memory doesn\'t get it'
VANISH = 'view-once photos and voice messages are never fetched'
PICTURES = 'media worker: photos, a video as six frames, and a sheet with an empty cell for a broken file'
NOT_OPENED = 'other people\'s stories are not opened, since that could count as viewing them; one that came with a message is shown'
STORY = 'a reply to a story says which one, look shows it, and each person\'s stories are only requested once'
ONCE_A_MINUTE = 'packs and saved GIFs are fetched at most once a minute, and a GIF that was just saved is still found'
OLDER = 'a chat with older unread messages that were never shown here stays unread after the answer, and the form says so'
LAY_OPEN = 'messages that changed while the form was open are not sent, the rest are'
AS_SEEN = 'approval only covers what the owner saw: another sticker with the same label, or a chat that was read again, needs a new one'
CHANGED = 'if the quoted message was changed or deleted after approval, the answer is held back'
LONG_PAUSE = 'a long pause applies to every batch: the next one stops, and new ones are refused until it is over'
HUNG = 'Telegram stops answering while a message is being sent: its state is unknown, the rest stops, and the connection is dropped'
PAUSE = 'pauses Telegram asks for: waited out while reading, reported right away while sending'
NOTES = 'a note can\'t pass for one of our own lines, and notes on hidden chats are not shown'
TOO_MUCH = 'read_chats: chats that don\'t fit are left for a separate call and don\'t count as read'
WAITING = 'wait_for_news reports a person who wrote; muted groups, chats on the never list, and the owner don\'t count'
BETWEEN = 'wait_for_news reports right away what came in between two calls, but not what was already read here or there before'
NOT_TRUSTED = 'the media worker is not trusted either: an answer that is not a JPEG, too large, or malformed is refused'
NAMES = 'a name that looks like one of our own lines is put in quotes, in the chat and in the form'
STORIES = 'stories: only those of the five most recent people per call, and none that keeps the client waiting'
EXACT = 'the owner sees every message with its exact text, all boxes checked, in one form for the whole batch'
NEWS = 'a message that came in after reading holds the answer back, and the chat stays unread'
LONG_AGO = 'a chat with new messages that was read long ago, and the reason says when that was'
STILL_FINE = 'a chat that was read long ago can be answered as long as nobody has written there since, whatever is sent'
HELD = 'when a message is held back, the answer shows what came in and counts it as read here, so the text can be fixed and sent again right away'
HELD_TOO = 'what came in is also shown when nothing can be sent, and for messages left out of a form'
HELD_OPEN = 'what came in is also shown when the form was open past the twelve hours'
HELD_FORTY = 'of more than forty new messages the newest are shown, and the chat stays unread on Telegram for the ones that were not'
HELD_UNSHOWN = 'the client learns what happened to a batch even if what came in can\'t be shown, and then that does not count as read'
ONE_BATCH = 'send_status for one batch shows only that one: no others, nothing scheduled, and no waiting for what is still being sent elsewhere'
MOVED = 'a scheduled message is marked in inbox and send_status once something was written in that chat'
MOVED_OLD = 'a message scheduled before version 1.3 is marked by its time, and Telegram is only asked once for each new message'
MOVED_LATE = 'checking the chats of scheduled messages never keeps inbox or send_status from answering, and both say what could not be checked'
TWICE = 'the same text twice to one chat: the second one is left out'
PACE = 'pacing: 4 to 10 seconds between chats, 1.5 to 3.5 within one, plus typing time for longer texts'
PINNED = 'a pinned chat is not an archived one, even though Telegram lists it in the archive too: it can be answered, and the never list still applies'
ARCHIVED = 'an archived chat can be messaged if the owner asked for exactly that one, but never somebody on the never list'
ON_READ = 'left on read: people who wrote last, were read, and got neither a message nor a reaction, newest first'
BORN = 'inbox starts with the birthdays of today and tomorrow in the owner\'s timezone, and only asks Telegram for them a few times a day'
DRAFTED = 'what was sent from here is marked, even after a restart, and left out when only the owner\'s own messages are asked for'
DATED = 'reading and searching by date: from the first day to the end of the last, in the owner\'s timezone'
MORE = 'reading by date says if there is more, and only counts as read if it goes up to the newest message'
TITLE = 'a YouTube link without a preview gets its title from Telegram, each video only once, and other links are left alone'
TITLES = 'link titles: only the five most recent per call, and none that keeps the client waiting'
SAVED = 'saved_files only shows the files in Saved Messages, ten at a time, counts everything else, and never opens a view-once one'
PHOTO = 'a photo from Saved Messages is sent as a new one with its caption, once it was looked at here'
ALBUM = 'several files are sent as one album with the caption on the first, but only types that Telegram allows together'
FILES = 'files: refused if they are not in Saved Messages, view-once, labeled as never sent, not described, or too many'
PERMISSION = 'a file that was changed after approval is held back, and the permission to use it is always fetched again'
LEFT_OUT = 'a message that can\'t be sent is left out and named, in the form and in the answer, and the rest is sent'
NOTHING = 'if nothing in a batch can be sent, the owner is not asked, and all problems are listed at once'
KEEP = 'a form that was not approved is kept for half an hour: it can be shown again unchanged, and approving it sends it once'
TOLD_HOW = 'a form that was not approved: the client is told whether the owner said no, closed it, or most likely never saw it'
ONE_FORM = 'an approval only fits the form it was given for: not one that was closed, not one that was shown again since'
USED_UP = 'an approval with nothing left to send is used up, and the form can be shown again'
EDITS = 'a text the owner changes in the form is sent the way they left it, and both versions are kept for the next drafts'
FIELD = 'a field left alone changes nothing, an emptied one means the message is not sent, and neither is a text that is too long'
SYMBOL = 'a text that contains the new-line symbol itself gets no field, since nobody could tell the two apart'
SMALL_FORM = 'the form stays small enough for clients: first the text fields go, then the last messages wait for the next batch'
DIRECT = 'a reply that quotes part of a message, and one without a sound, are sent that way'
LATER = 'a scheduled message is handed to Telegram for that time, and does not mark the chat as read'
NUMBER = 'the number of a scheduled message is not mistaken for one in the chat: what the owner typed under that number stays theirs'
BACK = 'a scheduled message can be taken back, even after a restart, and nothing else can'
TIMES = 'scheduling: not without a time of day, not in the past, not more than a year ahead, and not for things Telegram cannot schedule'
WAITS = 'send_status waits until everything is sent, and says so if it is not'
SEARCH = 'stickers: a search uses the saved list and pictures, and only asks Telegram for packs that changed'
SILENT = 'stickers: if Telegram does not answer, the saved list is used, and whatever came in before that is saved'
EMPTY_CELL = 'stickers: a picture that does not arrive leaves an empty cell, is named, and does not count as looked at'
AHEAD = 'stickers: missing small pictures are fetched one by one, each only once, until Telegram has had enough'
UNDRAWN = 'stickers: one that can\'t be drawn doesn\'t count as looked at, and a GIF without a cover is fetched whole'
SURVIVE = 'stickers: labels belong to the sticker, not to its position, so they survive changes to the pack'
ALL_NOTES = 'a note can have 4,000 characters; if all of them together are too long for one answer, the long ones are shortened'
DECLARED = 'the tools declare what they do: read, save a note, take back, send'
LOCAL_CALL = 'what is looked at on the server itself doesn\'t count as read by the client, and doesn\'t use up its news'
STRICT = 'rules: anything unknown or misspelled is an error, never silently ignored'
UNSIGNED = 'remote access: a token Cloudflare did not sign is refused, and new keys are used as soon as they arrive'
SETTINGS = 'remote access: it refuses to start without its settings, and checks signatures unless told that the tunnel does'
FRESH = 'Cloudflare\'s keys are refreshed regularly, readable only by the group, and a bad answer leaves the old ones in place'
NEARBY = 'a local client over stdio: reading, the approval form, and two clients at once'
PROVE = 'prove: uses every way of reading, transcribes a voice message that was not played yet, and reports any change Telegram noticed'
MODEL = 'get-model: every file is verified, a wrong one is not kept, and files that are already there are skipped'
ALONE = 'without a speech worker voice messages are not fetched, and look says why there is no transcript'
UNLABELLED = 'stickers and GIFs without a label can only be sent with "stickers": "all", and an empty label still means never'
SMALL = 'stdio without a running server says so, and the small commands don\'t load the large libraries'
PROMISES = 'promises: the most urgent first, at the top of inbox and in owner_notes, until they are done'
FITS = 'write_note: what makes no sense is refused before anything is saved, and an empty text next to it doesn\'t remove the note'
DONE_WITH = 'done with a chat: off the lists until that person writes again, or the owner takes it back'
SEEN = 'seen or not: whether one person has seen the owner\'s last message, in the chat and in the lists; in a group nobody can tell'
GONE_QUIET = 'gone quiet: people the owner wrote with a lot, both ways, where nobody has written for a while, the most messages first'
COUNTING = 'gone quiet: counting many chats never keeps the client waiting; the rest is counted later, and it stops when Telegram asks for a pause'
WHATS_NEW = 'what is new: after an update owner_notes shows it for a month, and inbox points to it for a week'
WHATS_EXISTS = 'what is new: every tool, argument, and field it names exists'
UNSEND = 'unsend: one of the owner\'s own messages is deleted for everybody after approval, and nothing else happens'
NOT_DELETED = 'unsend: nothing is deleted without approval, after the message was changed, or against the rules'
DELETED_NOTHING = 'unsend: it says so if Telegram deletes nothing or doesn\'t answer, and it doesn\'t count toward the limits'


def refused(what):
    return f'refused before the form is shown: {what}'


MUTANTS = {
    'ghostwriter/guard.py': [
        ('Telegram may transcribe', "    f.stories.GetStoriesByIDRequest, ", "    f.stories.GetStoriesByIDRequest, f.messages.TranscribeAudioRequest, ",
         KNOWN),
        ('showing as online allowed', "        if request.offline is not True:\n", "        if False:\n", 'guard: the account is never shown as online'),
        ('sending outside a batch', "    if not _sending.get():\n", "    if False:\n", GUARD),
        ('refused chats allowed', "    if to in refused:\n", "    if False:\n", GUARD),
        ('missing refused list ignored', "    if refused is None:\n", "    if False:\n", GUARD),
        ('requests without a chat allowed', "    if to is None:\n", "    if False:\n", GUARD),
        ('wrapped requests not unwrapped', "    while isinstance(request, WRAPPERS):", "    while False:",
         'guard: a wrapped request is judged by what is inside'),
        ('unknown requests allowed', "    if kind not in SENDING | DELETING:\n", "    if False:\n", KNOWN),
        ('anyone may sign in', "    if signing and kind in SIGNING:\n", "    if kind in SIGNING:\n", KNOWN),
        ('deleting counts as reading', "f.messages.GetSavedGifsRequest,", "f.messages.GetSavedGifsRequest, f.messages.DeleteHistoryRequest,", KNOWN),
        ('marking as read counts as reading', "    f.account.GetNotifySettingsRequest,\n", "    f.account.GetNotifySettingsRequest, f.messages.ReadHistoryRequest,\n",
         KNOWN),
        ('only the first request checked', "        for r in (request if utils.is_list_like(request) else (request,)):\n            check(r,", "        for r in (request[:1] if utils.is_list_like(request) else (request,)):\n            check(r,",
         'guard: every request in a list is checked before any of them is sent'),
        ('pauses waited out while sending', "        return 0 if _hurried.get() else self._flood_sleep_threshold\n", "        return self._flood_sleep_threshold\n",
         PAUSE),
        ('pauses never waited out', "        return 0 if _hurried.get() else self._flood_sleep_threshold\n", "        return 0\n", PAUSE),
        ('taking a message back refused', "    if kind is f.messages.DeleteScheduledMessagesRequest:\n        return\n", "", BACK),
        ('deleting without approval', "    if not _sending.get():\n", "    if not _sending.get() and kind not in DELETING:\n", ONE_ALONE),
        ('deleting without announcing it', "        if number is None or to != chat or list(request.id) != [number]:\n",
         "        if number is not None and (to != chat or list(request.id) != [number]):\n", ONE_ALONE),
        ('any message deleted', "to != chat or list(request.id) != [number]:", "to != chat:", ONE_ALONE),
        ('more than one message deleted', "list(request.id) != [number]:", "number not in request.id:", ONE_ALONE),
        ('deleted in another chat', "number is None or to != chat or list", "number is None or list", ONE_ALONE),
        ('deleted in a large group without naming it', "    large = isinstance(chat, int) and utils.resolve_id(chat)[1] is t.PeerChannel\n",
         "    large = False\n", ONE_ALONE),
        ('deleted for the owner only', " or request.revoke is not True else chat", " else chat", ONE_ALONE),
        ('an announcement never ends', "        _unsending.reset(token)\n", "        pass\n", ONE_ALONE),
    ],
    'ghostwriter/rules.py': [
        ('unknown keys accepted', "        if unknown:\n", "        if False:\n", STRICT),
        ('missing never accepted', "or not isinstance(data.get('never'), list):", "or False:", STRICT),
        ('true accepted as an id', "type(e['id']) is not int", "not isinstance(e['id'], int)", STRICT),
        ('names are case-sensitive', "    return re.findall(r'\\w+', text.casefold())", "    return re.findall(r'\\w+', text)",
         'rules: a name matches the username, the display name, or a whole word of either, ignoring case'),
        ('part of a word matches', "have[i:i + len(wanted)] == wanted for", "' '.join(have[i:]).startswith(' '.join(wanted)) for",
         'rules: a name matches the username, the display name, or a whole word of either, ignoring case'),
        ('login codes shown', "return chat_id in SERVICE or any(", "return any(",
         'rules: Telegram\'s own accounts are always hidden, no matter what the rules say'),
        ('hidden chats shown', "return chat_id in SERVICE or any(self._matches(e, chat_id, *names) for e in self.hide)", "return chat_id in SERVICE",
         HIDDEN),
        ('never list ignored', "    if rules.is_never(chat.id, chat.name, chat.username):\n", "    if False:\n", refused('somebody on the never list')),
        ('archived chats messaged', "    if chat.archived and not archived:\n", "    if False:\n", refused('an archived chat')),
        ('bots messaged', "    if chat.kind == 'bot':\n        return 'this is a bot'\n", "", refused('a bot')),
        ('channels messaged', "    if chat.kind not in ('person', 'group', 'self'):\n", "    if False:\n", refused('a channel')),
        ('deleted accounts messaged', "    if chat.gone:\n", "    if False:\n", refused('a deleted account')),
        ('broken file treated as empty', "            raise BadRules(f'rules.json is not valid ({type(e).__name__})') from None", "            data = {'never': []}",
         'without a valid rules.json nothing is shown and nothing is sent'),
        ('quiet entries reported', "if not e.get('quiet') and not any(", "if not any(",
         'owner_notes shows the owner\'s guide and warns about a rule that matches no chat'),
        ('quiet accepts anything', "                    or type(e.get('quiet', True)) is not bool \\\n", "", STRICT),
        ('typos not reported', "        return [e for e in self.never if not e.get('quiet') and not any(", "        return [e for e in self.never if False and not any(",
         'owner_notes shows the owner\'s guide and warns about a rule that matches no chat'),
        ('all stickers by default', "data.get('stickers') == 'all'", "data.get('stickers', 'all') == 'all'",
         'stickers and GIFs: only the ones that can be sent are listed, with their labels'),
        ('empty label treated as none', "if self.any_sticker and said is None else None", "if self.any_sticker else None", UNLABELLED),
        ('never label ignored', "        return said or (", "        return said if said == '' else said or (", refused('a sticker that is never sent')),
        ('any value accepted for stickers', "        if data.get('stickers', 'labeled') not in ('labeled', 'all'):\n", "        if False:\n", STRICT),
        ('asking for the archive opens the never list', "    if rules.is_never(chat.id, chat.name, chat.username):\n", "    if not archived and rules.is_never(chat.id, chat.name, chat.username):\n",
         ARCHIVED),
        ('asking for the archive opens bots', "    if chat.kind == 'bot':\n", "    if chat.kind == 'bot' and not archived:\n", ARCHIVED),
        ('last day left out', " + datetime.timedelta(days=1) if end and not found[4] else at", "", DATED),
        ('a minute lasts a day', " if end and not found[4] else at", " if end else at", DATED),
        ('wrong timezone for dates', "tzinfo=self.tz)", "tzinfo=datetime.timezone.utc)", DATED),
        ('impossible dates crash', "        except (AttributeError, ValueError):\n            raise BadTime", "        except AttributeError:\n            raise BadTime", DATED),
    ],
    'ghostwriter/view.py': [
        ('invisible characters kept', "    odd = ''.join(c for c in set(text) if unseen(c))\n", "    odd = ''\n",
         'characters that hide or reverse text are removed from names and messages'),
        ('filler characters kept', " or c in FILLERS\n", "\n", UNSEEN),
        ('tag characters kept', "kind in ('Cc', 'Cf', 'Cs',", "kind in ('Cc', 'Cs',", UNSEEN),
        ('unassigned characters kept', "or kind == 'Cn' and not", "or False and not", UNSEEN),
        ('combined emoji taken apart', "lambda m: m[1] or (", "lambda m: (", UNSEEN),
        ('empty lines kept', "    return re.sub(r'\\n{3,}', '\\n\\n', ", "    return str(", AS_THEY_ARE),
        ('look-alike letters accepted', "        return c in ALIKE or not c.isascii()", "        return not c.isascii()",
         refused('letters from another alphabet in a normal word')),
        ('styled letters accepted', "c in ALIKE or not c.isascii() and", "c in ALIKE or False and", refused('styled letters')),
        ('other languages refused', " and all(odd(c) or unicodedata.name(c, '').startswith('LATIN') for c in word)", "", AS_THEY_ARE),
        ('look-alike names not compared', " or skeleton(one) != '' and skeleton(one) == skeleton(two)", "",
         'somebody who copies a friend\'s name with look-alike letters is pointed out in the form'),
        ('names can pass for lines', "if any(c in name for c in ':|[') or skeleton", "if skeleton", NAMES),
        ('quotes inside names kept', ".replace('\"', \"'\") or 'no name'", " or 'no name'", NAMES),
        ('cut without saying so', "    return text if len(text) <= most else f'{text[:most].rstrip()}... [", "    return one_line(text, most) if len(text) else f'{text[:most].rstrip()}... [",
         'a long quoted message is cut in the form, which says how much is missing'),
        ('new picture not noticed', "    return f'{kind} {getattr(m.photo or m.document, \"id\", 0) if kind else 0} {m.message}'", "    return m.message",
         CHANGED),
        ('new pictures marked as not played', "    return bool(m.media_unread) and media_kind(m) in ('voice', 'round')\n", "    return bool(m.media_unread)\n",
         NOT_YET),
        ('transcribed counts as played', "    if unheard(m):\n", "    elif unheard(m):\n", NOT_YET),
        ('stories not mentioned', "    if isinstance(m.reply_to, t.MessageReplyStoryHeader):\n", "    if False:\n", STORY),
        ('extra lines not marked', "text.replace('\\n', '\\n    | ')", "text", 'the second line of a message can\'t pass for another message'),
        ('somebody named me not quoted', " or skeleton(name) == 'me' else name", " else name", 'somebody named "me" is shown in quotes'),
        ('view-once ignored', "    return bool(getattr(m.media, 'ttl_seconds', None))", "    return False", VANISH),
        ('names starting with a bracket not quoted', "in ':|[')", "in ':|')", NAMES),
        ('length counted wrong', "    return len(text.encode('utf-16-le')) // 2\n", "    return len(text)\n", refused('characters that count twice toward the 4096')),
        ('curly quotes from a phone kept', "clean(text).translate(PLAIN)", "clean(text)", EDITS),
        ('invisible characters from the form kept', "clean(text).translate(PLAIN)", "text.translate(PLAIN)", EDITS),
        ('spaces after a new line kept', "tidy(re.sub(r'\\n +', '\\n', clean(text).translate(PLAIN)))", "tidy(clean(text).translate(PLAIN))", EDITS),
        ('longer ids taken for videos', "([\\w-]{11})(?![\\w-])')", "([\\w-]{11})')", TITLE),
        ('title looked up despite a preview', "    return [v for v in found if not (own and own.title and v in YOUTUBE.findall(own.url))]", "    return list(found)", TITLE),
        ('links behind words ignored', "*links]", "]", TITLE),
        ('titles not shown', "    parts += [f'[YouTube: {x}]' for x in titles]\n", "", TITLE),
        ('drafts not marked', "    parts = ['[drafted here]'] if drafted else []\n", "    parts = []\n", DRAFTED),
        ('no year on an old message', "{f\" {at:%Y}\" * (at.year != datetime.datetime.fromtimestamp(now, tz).year)}", "", GONE_QUIET),
        ('a year on every message', "{f\" {at:%Y}\" * (at.year != datetime.datetime.fromtimestamp(now, tz).year)}", "{f\" {at:%Y}\"}", ON_READ),
    ],
    'ghostwriter/store.py': [
        ('labels read only once', "        if at != self._labels_at:\n", "        if self._labels_at is None:\n",
         'stickers: changes to labels.json apply right away, and nothing is sent while it can\'t be read'),
        ('incomplete line is fatal', "                    except ValueError:                          # half a line, from an interrupted write\n                        continue\n", "                    except KeyError:\n                        continue\n",
         'the log of sent messages records every step, is private, and survives an incomplete line'),
        ('log readable by everybody', "os.O_APPEND, 0o600)", "os.O_APPEND, 0o644)",
         'the log of sent messages records every step, is private, and survives an incomplete line'),
        ('broken state treated as empty', "    except FileNotFoundError:\n        return empty\n", "    except (FileNotFoundError, ValueError):\n        return empty\n",
         'state files are private and always replaced as a whole, and one that can\'t be read is never overwritten'),
        ('daily limit never resets', " if e['t'] >= since or since <= e.get('at', 0) <= now}", "}", 'limit: messages per day'),
        ('gaps ignored', "        if old_top and low <= old_top:", "        if old_top:", STRETCH),
        ('any older page counts', "        if top and before >= old_low:\n", "        if top:\n", STRETCH),
        ('short pause replaces a long one', "max(until, self.state.get('rest_until', 0))", "until", LONG_PAUSE),
        ('old log lines never forgotten', "        for old in [k for k, e in self._sent.items() if not self._is_recent(e)]:\n            del self._sent[old]\n", "", KEPT),
        ('old log lines loaded again', "        return {key: entry for key, entry in out.items() if self._is_recent(entry)}", "        return out", KEPT),
        ('scheduled ones forgotten', "max(entry['t'], entry.get('at', 0))", "entry['t']", KEPT),
        ('all changed drafts loaded again', "collections.deque(self._lines('edits.jsonl'), 10)", "collections.deque(self._lines('edits.jsonl'))", KEPT),
        ('scheduled ones free on the day they are sent', " or since <= e.get('at', 0) <= now}", "}", LATER),
        ('scheduled ones count every day', "since <= e.get('at', 0) <= now}", "since <= e.get('at', 0)}", LATER),
        ('sent ones still listed as scheduled', "e.get('state') == 'scheduled' and e['at'] > self.now()]", "e.get('state') == 'scheduled']", LATER),
        ('ones taken back still listed', "e.get('state') == 'scheduled' and e['at'] > self.now()]", "'at' in e and e['at'] > self.now()]", BACK),
        ('only recognized by number', "        return m.id in self._numbers.get(chat_id, ()) or any(", "        return m.id in self._numbers.get(chat_id, ()) or 0 and any(", LATER),
        ('same text recognized at any time', " and (m.from_scheduled or abs(m.date.timestamp() - at) < AROUND)\n", "\n", LATER),
        ('any text recognized at that time', "            (m.message or '') in texts and (m.from_scheduled", "            (m.from_scheduled", LATER),
        ('not recognized by its time', "(m.from_scheduled or abs(m.date.timestamp() - at) < AROUND)", "m.from_scheduled", LATER),
        ('not recognized if sent early', "(m.from_scheduled or abs(m.date.timestamp() - at) < AROUND)", "abs(m.date.timestamp() - at) < AROUND", NUMBER),
        ('log of version 1.0 not understood', " or [n for n in (entry.get('id'),) if n]", "", DRAFTED),
        ('pictures of any size kept', "        if len(picture) <= SMALL_MOST:\n", "        if True:\n", UNDRAWN),
        ('pictures readable by everybody', "            os.makedirs(self.path('small'), 0o700, exist_ok=True)\n", "            os.makedirs(self.path('small'), 0o755, exist_ok=True)\n",
         SEARCH),
        ('the number of a promise used twice', "            self.lists['count'] += 1\n", "            self.lists['count'] = len(self.lists['promises']) + 1\n",
         PROMISES),
        ('the same promise listed twice', "if p['chat'] == chat_id and p['what'].casefold() == what.casefold()), None)", "if False), None)", PROMISES),
        ('the same promise to somebody else replaces it', "if p['chat'] == chat_id and p['what']", "if p['what']", PROMISES),
        ('a promise keeps its old date', "        found |= {'to': to, 'due': due}\n", "        found.setdefault('to', to), found.setdefault('due', due)\n",
         PROMISES),
        ('promises lost in a restart', "        found |= {'to': to, 'due': due}\n        self._keep_lists()\n", "        found |= {'to': to, 'due': due}\n",
         PROMISES),
        ('a promise comes back after a restart', "        self.lists['promises'].remove(self.promised(n))\n        self._keep_lists()\n",
         "        self.lists['promises'].remove(self.promised(n))\n", PROMISES),
        ('done chats lost in a restart', "            self.lists[which][str(chat_id)] = value\n        self._keep_lists()\n",
         "            self.lists[which][str(chat_id)] = value\n", DONE_WITH),
        ('done with a chat forever', "        return chat.top <= self.lists['done'].get(str(chat.id), -1)\n",
         "        return str(chat.id) in self.lists['done']\n", DONE_WITH),
        ('done, but not with the newest message', "        return chat.top <= self.lists['done']", "        return chat.top < self.lists['done']", DONE_WITH),
        ('done can\'t be undone', "        self.lists[which].pop(str(chat_id), None)\n", "", DONE_WITH),
        ('chats counted every time', "        return tuple(found) if top == chat.top else None\n", "        return None\n", GONE_QUIET),
        ('an old count is used', "        return tuple(found) if top == chat.top else None\n", "        return tuple(found) if found else None\n", GONE_QUIET),
        ('counts lost in a restart', "        save(self.path('counts.json'), self._counts)\n", "", GONE_QUIET),
        ('everything is new on a new server', "known[version] = 0 if self.new else round(self.now())", "known[version] = round(self.now())", WHATS_NEW),
        ('nothing is ever new', "known[version] = 0 if self.new else round(self.now())", "known[version] = 0", WHATS_NEW),
        ('new again after every restart', "            known[version] = 0 if self.new else round(self.now())\n            save(self.path('state.json'), self.state)\n",
         "            known[version] = 0 if self.new else round(self.now())\n", WHATS_NEW),
    ],
    'ghostwriter/account.py': [
        ('fewer new messages shown', "NEWS_MOST = 40 ", "NEWS_MOST = 30 ", HELD_FORTY),
        ('messages from before shown too', "offset_id=before, min_id=after), 0)", "offset_id=before), 0)", HELD),
        ('older unread messages mentioned again', "messages[-1].id >= chat.top and not after:\n", "messages[-1].id >= chat.top:\n", HELD),
        ('messages that were read count as new', "            return m.id > entry['seen'] if 'seen' in entry else", "            return True if 'seen' in entry else", MOVED),
        ('messages from before scheduling count as new', " else m.date.timestamp() > entry['t']\n", " else True\n", MOVED_OLD),
        ('Telegram\'s own lines mark a scheduled message', "            return is_later(m) and m.action is None and not self.drafted(chat, m)\n",
         "            return is_later(m) and not self.drafted(chat, m)\n", MOVED),
        ('our own messages mark a scheduled message', "            return is_later(m) and m.action is None and not self.drafted(chat, m)\n",
         "            return is_later(m) and m.action is None\n", MOVED),
        ('Telegram asked without a need', "        if is_new(chat.last):\n            return chat.last\n", "", MOVED_OLD),
        ('Telegram asked every time', "        if top != chat.top:\n            before = await", "        if True:\n            before = await", MOVED_OLD),
        ('a new message hidden by our own answer', "        if is_new(chat.last):\n            return chat.last\n", "        return chat.last if is_new(chat.last) else None\n", MOVED),
        ('sticker packs cached forever', "        if self.clock() - at > PACKS:\n", "        if not stickers:\n",
         'stickers: labels belong to the sticker, not to its position, so they survive changes to the pack'),
        ('Saved Messages listed', "return chat.kind not in ('self', 'service') and", "return", HIDDEN),
        ('shared names accepted', "        if len(found) == 1:\n", "        if found:\n", 'a name shared by two chats is refused, and both ids are listed'),
        ('chat list never refreshed', "            if fresh or self.clock() - self._chats_at < 3:\n", "            if True:\n",
         'a chat can be found by id, @username, or exact name, ignoring case'),
        ('view-once media opened', "        if view.once(m):\n", "        if False:\n", VANISH),
        ('large videos fetched', "            if (m.file.size or 0) <= VIDEO_MOST:\n", "            if True:\n",
         'look: a video that is too large to fetch only shows its cover'),
        ('default mute ignored', "self._default.get(kind, False) if until is None else", "False if until is None else",
         'a chat muted by the default for its type is shown as muted'),
        ('hidden chats found by search', "or not self.shown(where := self._chat(m.chat)) or since", "or not (where := self._chat(m.chat)) or since",
         HIDDEN),
        ('upgraded hidden group shown', "            if new and not self.shown(", "            if False and not self.shown(",
         'a hidden group stays hidden in search after it was upgraded to a large one'),
        ('own messages filtered by Telegram', " if chat.kind in ('group', 'channel') else {}\n        out, drafted", "\n        out, drafted",
         'the owner\'s own messages in a one-on-one chat are found no matter how far back, in search too'),
        ('group not filtered by Telegram', "        options = {'from_user': 'me'} if chat.kind == 'group' and not everybody else {}\n", "        options = {}\n",
         'in a group only a new message by the owner holds an answer back'),
        ('asked about every time', "            self._wrote.add(chat.id)\n", "            return True\n", STRANGER),
        ('everybody counted as known', "        return chat.seen_to > 0 or chat.id in self._wrote\n", "        return True\n", STRANGER),
        ('transcribed every time', "        if key not in self._heard:\n", "        if True:\n", HEARD),
        ('forwarded copies transcribed again', "        return m.document.id if m.document else (m.chat_id, m.id)\n", "        return m.chat_id, m.id\n", HEARD),
        ('quotes inside transcripts kept', "said.replace('\"', \"'\") or", "said or", HEARD),
        ('view-once voice transcribed', " and not view.once(m) and self._sound(m) not in", " and self._sound(m) not in", NEWEST),
        ('oldest transcribed first', "        for m in reversed(messages):\n            if view.media_kind(m) in", "        for m in messages:\n            if view.media_kind(m) in",
         NEWEST),
        ('long ones transcribed unasked', "                    and (m.file.duration or 0) <= HEAR_LONGEST and m.file.size", "                    and m.file.size",
         NEWEST),
        ('huge ones transcribed unasked', " and m.file.size <= VIDEO_MOST and self.clock() < until:\n", " and self.clock() < until:\n", NEWEST),
        ('huge file fetched when asked', "'' if (m.file.size or 0) <= VIDEO_MOST else 'too large to fetch'", "''", NEWEST),
        ('waits for a stuck worker', "asyncio.timeout(until - self.clock())", "asyncio.timeout(60)", HANGS),
        ('one failed transcript breaks reading', "contextlib.suppress(Failed, errors.RPCError, TimeoutError)", "contextlib.suppress(errors.RPCError, TimeoutError)",
         UNHEARD),
        ('every story opened', "            elif whose and (m.out or pid == self.me.id) and", "            elif whose and", NOT_OPENED),
        ('stories replied to not opened', "            elif whose and (m.out or pid == self.me.id) and", "            elif whose and pid == self.me.id and",
         STORY),
        ('included story ignored', "            if isinstance(getattr(m.media, 'story', None), t.StoryItem):\n", "            if False:\n",
         NOT_OPENED),
        ('stories fetched every time', " and self.clock() - self._stories.get((pid, number), (-1e9,))[0] > PACKS:\n", ":\n", STORY),
        ('unknown people break it', "            except (ValueError, errors.BadRequestError):", "            except ZeroDivisionError:",
         'a story from somebody this account has never met doesn\'t break reading'),
        ('huge stickers fetched', "        if document.size > FILE_MOST:", "        if False:", 'a file that is too large to be a real sticker is not fetched'),
        ('lists fetched every time', "        if fresh or self.clock() - at > LISTS:\n", "        if True:\n", ONCE_A_MINUTE),
        ('new GIFs not found', " or (await self.gifs(fresh=True)).get(ref)", "", ONCE_A_MINUTE),
        ('older unread messages ignored', "        if not chat.unread or low <= chat.read_to + 1:\n", "        if True:\n", OLDER),
        ('our own messages count as news', "if m.action is None and not self.drafted(chat, m)]", "if m.action is None]",
         'two messages to one person are sent in order: the first does not hold back the second'),
        ('older unread messages not mentioned', "        if new < chat.unread and messages and messages[-1].id >= chat.top and not after:\n", "        if False:\n",
         'read_chats: the unread messages plus four before them, at least twelve, at most sixty'),
        ('fetched without a worker', "            speech.must_be_here()\n", "", ALONE),
        ('pinned counts as archived', "raw.folder_id == ARCHIVE", "raw.folder_id is not None", PINNED),
        ('Telegram\'s own lines count as news', "if m.action is None and not self.drafted(chat, m)]", "if not self.drafted(chat, m)]", NEWS),
        ('other people\'s words marked as drafted', "        return bool(m.out) and self.store.ours(chat.id, m)\n", "        return self.store.ours(chat.id, m)\n", LATER),
        ('drafts passed off as the owner\'s words', "            if typed and self.store.ours(chat.id, m):\n", "            if False:\n", DRAFTED),
        ('drafts not counted as messages', "(await self._own(chat, 1, typed=False))[0]", "(await self._own(chat, 1))[0]", STRANGER),
        ('drafts not marked in a chat', "self._heard.get(self._sound(m), ''), self.drafted(chat, m),", "self._heard.get(self._sound(m), ''), False,", DRAFTED),
        ('a number together with a date', "limit=BACK_MOST if until and options.get('offset_id') else limit,", "limit=limit,", DATED),
        ('older messages shown', "            if since and m.date < since:\n                break\n            out += [m]", "            out += [m]", DATED),
        ('newer messages shown', "            out += [m] if not until or m.date < until else []\n", "            out.append(m)\n", DATED),
        ('older messages by the owner shown', "            if since and m.date < since:\n                break\n            if not m.out", "            if not m.out", DATED),
        ('newer messages by the owner shown', "            if not m.out or until and m.date >= until:\n", "            if not m.out:\n", DATED),
        ('older messages found', " or since and m.date < since \\\n                    or until", " \\\n                    or until", DATED),
        ('newer messages found', "or since and m.date < since \\\n                    or until and m.date >= until:\n", "or since and m.date < since:\n", DATED),
        ('birthdays in the wrong timezone', "        today = datetime.datetime.fromtimestamp(self.store.now(), tz).date()\n", "        today = datetime.datetime.fromtimestamp(self.store.now(), datetime.timezone.utc).date()\n",
         BORN),
        ('birthdays fetched every time', "        if day != today or self.clock() - at > BIRTHDAYS:\n", "        if True:\n", BORN),
        ('yesterday\'s birthdays shown', "        if day != today or self.clock() - at > BIRTHDAYS:\n", "        if self.clock() - at > BIRTHDAYS:\n", BORN),
        ('birthdays fetched once a day', "        if day != today or self.clock() - at > BIRTHDAYS:\n", "        if day != today:\n", BORN),
        ('no birthdays, no inbox', "            except (errors.RPCError, TimeoutError):\n                return []\n", "            except ZeroDivisionError:\n                return []\n", BORN),
        ('birthdays of hidden people shown', "        return [x for x in found if self.shown(x[0])]\n", "        return found\n", BORN),
        ('tomorrow forgotten', "('tomorrow', today + datetime.timedelta(days=1))", "('tomorrow', today)", BORN),
        ('age made up', "then.year - born.year if born.year else 0", "then.year - (born.year or 0)", BORN),
        ('every pack fetched', "                        if have.get(pack.id, {}).get('hash') != pack.hash:\n", "                        if True:\n", SEARCH),
        ('changed packs not noticed', "                        if have.get(pack.id, {}).get('hash') != pack.hash:\n", "                        if pack.id not in have:\n", SURVIVE),
        ('changed pack taken from memory', "                            self._packs.pop(pack.id, None)\n", "", SEARCH),
        ('waits for the list forever', "                async with asyncio.timeout(INDEX_WAIT):\n", "                async with asyncio.timeout(None):\n", SILENT),
        ('saved list not used', "                if not have or isinstance(", "                if True or isinstance(", SILENT),
        ('ended login hidden by the saved list', "                if not have or isinstance(e, (errors.UnauthorizedError, errors.AuthKeyError)):\n", "                if not have:\n", SILENT),
        ('packs that came in lost', "                print(f'stickers: Telegram did not list them all", "                have = {p['id']: p for p in before}\n                print(f'stickers: Telegram did not list them all",
         SILENT),
        ('small pictures fetched every time', "        if picture := self.store.small(number):\n            return picture\n", "", SEARCH),
        ('picture of another sticker', "        if str(d.id) != number:  ", "        if False:  ", SILENT),
        ('sticker without a cover not fetched', "        elif d.mime_type != 'application/x-tgsticker' and d.size <= WHOLE_MOST:\n", "        elif False:\n", UNDRAWN),
        ('animation taken for a picture', "        elif d.mime_type != 'application/x-tgsticker' and d.size <= WHOLE_MOST:\n", "        elif d.size <= WHOLE_MOST:\n", UNDRAWN),
        ('huge GIF fetched whole', " and d.size <= WHOLE_MOST:\n            picture", ":\n            picture", UNDRAWN),
        ('pictures fetched that can\'t be sent', "            if self.rules and self.rules.shows(self.store.labels(), number) is not None and not self.store.small(number):\n", "            if not self.store.small(number):\n",
         AHEAD),
        ('"all" not respected', "self.rules.shows(self.store.labels(), number) is not None", "self.store.labels().get(number)", AHEAD),
        ('pictures fetched twice', "is not None and not self.store.small(number):\n", "is not None:\n", AHEAD),
        ('keeps asking after many failures', "                    if failed == 5:  ", "                    if False:  ", AHEAD),
        ('one failed picture is fatal', "                except (Unknown, TimeoutError, ConnectionError, errors.RPCError):\n                    failed += 1\n", "                except ZeroDivisionError:\n                    failed += 1\n",
         AHEAD),
        ('all pictures at once', "                await self.sleep(0.4)\n", "", AHEAD),
        ('titles looked up again', " for v in found if v not in self._titles))", " for v in found))", TITLE),
        ('oldest titles first', "for m in reversed(messages) if (found := view.videos(m))}", "for m in messages if (found := view.videos(m))}", TITLES),
        ('all titles at once', "for v in new[:EXTRA_MOST]))", "for v in new))", TITLES),
        ('waits for a title forever', "            async with asyncio.timeout(EXTRA_WAIT):\n                await asyncio.gather", "            async with asyncio.timeout(None):\n                await asyncio.gather", TITLES),
        ('no title yet counts as none', "            if not isinstance(page, t.WebPagePending):\n", "            if True:\n", TITLE),
        ('a failed title breaks reading', "            except (errors.RPCError, ConnectionError):\n                return\n", "            except ZeroDivisionError:\n                return\n", TITLE),
        ('a reaction doesn\'t count as an answer', "            if theirs and not self._reacted(theirs):\n", "            if theirs:\n", ON_READ),
        ('an old reaction counts as an answer', "r.my and r.date >= theirs[0].date for", "r.my for", ON_READ),
        ('only reactions to the last message count', " \\\n            or any(r.my and r.date >= theirs[0].date for m in theirs for r in of(m, 'recent_reactions'))", "", ON_READ),
        ('unread chats listed as left on read', " or c.is_unread or not c.last", " or not c.last", ON_READ),
        ('archived chats listed as left on read', " or c.archived or c.is_unread", " or c.is_unread", ON_READ),
        ('deleted accounts listed as left on read', " or c.gone or c.archived", " or c.archived", ON_READ),
        ('groups listed as left on read', "            if c.kind != 'person' or c.gone", "            if c.gone", ON_READ),
        ('no limit to how long ago', " or c.last.date < since \\\n", " \\\n", ON_READ),
        ('hidden people listed as left on read', "or not self.shown(c) or self.store.is_done(c) or self._reacted([c.last]):",
         "or self.store.is_done(c) or self._reacted([c.last]):", ON_READ),
        ('a call counts as a message', "await self._walk(c.peer, 30)) if m.action is None]\n", "await self._walk(c.peer, 30))]\n", ON_READ),
        ('counts past the owner\'s last message', "itertools.takewhile(lambda m: not m.out,", "filter(lambda m: not m.out,", ON_READ),
        ('oldest first in left on read', "key=lambda x: x[1][0].date, reverse=True)", "key=lambda x: x[1][0].date)", ON_READ),
        ('asked even if the list already says it', "or self.store.is_done(c) or self._reacted([c.last]):", "or self.store.is_done(c):", ON_READ),
        ('asked every time', "            if top != c.top or self.clock() - at > ENDS:\n", "            if True:\n", ON_READ),
        ('new messages not noticed in left on read', "            if top != c.top or self.clock() - at > ENDS:\n", "            if self.clock() - at > ENDS:\n", ON_READ),
        ('new reactions not noticed in left on read', "            if top != c.top or self.clock() - at > ENDS:\n", "            if top != c.top:\n", ON_READ),
        ('view-once files listed', "        files = [m for m in found if view.media_kind(m) and not view.once(m)]\n", "        files = [m for m in found if view.media_kind(m)]\n", SAVED),
        ('other saved messages shown', "        files = [m for m in found if view.media_kind(m) and not view.once(m)]\n", "        files = [m for m in found if not view.once(m)]\n", SAVED),
        ('saved files of all time', "self._walk(t.InputPeerSelf(), 100, since, offset_id=before)", "self._walk(t.InputPeerSelf(), 100, offset_id=before)", SAVED),
        ('all stories at once', "in [*wanted.items()][:most]:", "in [*wanted.items()]:", STORIES),
        ('oldest stories first', "        for m in reversed(messages):\n            whose, number", "        for m in messages:\n            whose, number", STORIES),
        ('waits for a story forever', "            async with asyncio.timeout(EXTRA_WAIT):\n                await self._know", "            async with asyncio.timeout(None):\n                await self._know", STORIES),
        ('a pause for stories breaks reading', "        with contextlib.suppress(errors.RPCError, TimeoutError):\n            async with asyncio.timeout(EXTRA_WAIT):", "        with contextlib.suppress(TimeoutError):\n            async with asyncio.timeout(EXTRA_WAIT):",
         STORIES),
        ('somebody done with is still listed as left on read', "or not self.shown(c) or self.store.is_done(c) or", "or not self.shown(c) or", DONE_WITH),
        ('seen taken from what the owner read', "raw.top_message, raw.read_outbox_max_id\n", "raw.top_message, raw.read_inbox_max_id\n", SEEN),
        ('groups listed as gone quiet', "if c.kind == 'person' and c.last and c.last.date < since", "if c.last and c.last.date < since", GONE_QUIET),
        ('recent chats listed as gone quiet', " and c.last.date < since\n", "\n", GONE_QUIET),
        ('people who are never messaged listed as gone quiet', "                 and not why_not(self.rules, c) and", "                 and self.shown(c) and",
         GONE_QUIET),
        ('somebody done with listed as gone quiet', "why_not(self.rules, c) and not self.store.is_done(c) and", "why_not(self.rules, c) and", GONE_QUIET),
        ('nudge=false ignored', " and not self.store.no_nudge(c)]", "]", GONE_QUIET),
        ('a few messages are enough', "n[0] >= MUCH and n[1] >= SHARE", "n[1] >= SHARE", GONE_QUIET),
        ('only the other person wrote', "n[0] >= MUCH and n[1] >= SHARE", "n[0] >= MUCH", GONE_QUIET),
        ('exactly enough is not enough', "n[0] >= MUCH and n[1] >= SHARE", "n[0] > MUCH and n[1] > SHARE", GONE_QUIET),
        ('the fewest messages first', "key=lambda x: -x[1]), \\\n", "key=lambda x: x[1]), \\\n", GONE_QUIET),
        ('everybody\'s messages counted as the owner\'s', "sum(bool(m.out) for m in page)", "len(page)", GONE_QUIET),
        ('only the last page counted', "self.store.keep_count(c, page.total,", "self.store.keep_count(c, len(page),", GONE_QUIET),
        ('counting ignores its time limit', "            async with asyncio.timeout(patience):\n                for c in quiet:",
         "            async with asyncio.timeout(20):\n                for c in quiet:", COUNTING),
        ('a pause ends the whole list', "        with contextlib.suppress(errors.RPCError, TimeoutError):\n            async with asyncio.timeout(patience):",
         "        with contextlib.suppress(TimeoutError):\n            async with asyncio.timeout(patience):", COUNTING),
        ('uncounted chats not mentioned', "            sum(n is None for _, n in many)\n", "            0\n", COUNTING),
        ('counting too slowly', "                        await self.sleep(0.5)\n", "                        await self.sleep(5)\n", COUNTING),
    ],
    'ghostwriter/outbox.py': [
        ('what came in is dropped', "        self.new = new or {}\n", "        self.new = {}\n", HELD_TOO),
        ('what came in is dropped for a message that is left out', "                new |= getattr(e, 'new', {})\n", "", HELD_TOO),
        ('what came in is dropped when nothing can be sent', "            raise Refused('\\n'.join(left), new)\n", "            raise Refused('\\n'.join(left))\n", HELD_TOO),
        ('what came in is not passed on', "            raise Refused(new, {chat.id: (chat, top)})\n", "            raise Refused(new)\n", HELD_OPEN),
        ('a held message not marked', "                item.new = True\n", "", HELD),
        ('shown again and again', "                if i.new and (self.store.seen(i.chat.id) or (0,))[0] <= i.seen[0]}\n", "                if i.new}\n", HELD),
        ('every message counts as held', "                if i.new and (self.store.seen", "                if (self.store.seen", HELD),
        ('an answered form stays open', "        return key in (kept := self._kept()) and kept[key].open\n", "        return False\n", HELD_OPEN),
        ('a closed form counts as open', "        return key in (kept := self._kept()) and kept[key].open\n", "        return key in self._kept()\n", USED_UP),
        ('what was read is not in the log', "first=self._is_first(i), seen=i.seen[0],\n", "first=self._is_first(i),\n", MOVED_OLD),
        ('waits for other batches too', "                for r in batches:\n                    await r.done.wait()\n",
         "                for r in self.batches.values():\n                    await r.done.wait()\n", ONE_BATCH),
        ('yesterday\'s batch not found', "self.store.logged(ALL if rid else hours)", "self.store.logged(hours)", ONE_BATCH),
        ('every batch is listed', "            if found != rid if rid else (found, n) in waiting:\n", "            if not rid and (found, n) in waiting:\n", ONE_BATCH),
        ('scheduled messages listed twice', "            if found != rid if rid else (found, n) in waiting:\n", "            if rid and found != rid:\n", LATER),
        ('one batch and everything scheduled', "        if waiting and not rid:\n", "        if waiting:\n", ONE_BATCH),
        ('an unknown batch is not named', "(f'there was no batch {rid} in the last week' if rid else 'nothing was sent in that time')", "'nothing was sent in that time'", ONE_BATCH),
        ('not marked in its batch', "{f\" ({why})\" if why else \"\"}{marks.get((found, n), \"\")}')", "{f\" ({why})\" if why else \"\"}')", MOVED),
        ('not marked among the scheduled ones', "{self._still(e)}{marks.get((found, n), \"\")}'\n", "{self._still(e)}'\n", MOVED),
        ('scheduled messages shown in every chat', "for (found, n), e in self.store.waiting().items() if e['chat'] == chat.id]", "for (found, n), e in self.store.waiting().items()]", MOVED),
        ('a scheduled text cut short in its chat', "{self._told(e, 400)}", "{self._told(e)}", MOVED),
        ('wrong names accepted', "        if ' '.join(m.to.split()).strip('\"').casefold() != chat.name.casefold():\n", "        if False:\n",
         refused('a wrong name')),
        ('chats answered without reading', "            raise Refused('read the chat first, then answer: it was never read here')\n", "            pass\n",
         refused('a chat that was never read here')),
        ('reading never expires', "        if self.now() - at > rules.limits['read_hours'] * 3600 and chat.top > top \\\n", "        if not at \\\n", refused(LONG_AGO)),
        ('reading expires after a day', "rules.limits['read_hours'] * 3600 and chat.top > top", "rules.limits['read_hours'] * 7200 and chat.top > top", refused(LONG_AGO)),
        ('new messages checked too early', "        if self.now() - at > rules.limits['read_hours'] * 3600 and chat.top > top \\\n", "        if chat.top > top \\\n", refused(LONG_AGO)),
        ('every new number counts as a new message', "                and (new := self._new(*await self.account.news(chat, top, everybody=True), at)):\n",
         "                and (new := self._new(1, 0, at)):\n", STILL_FINE),
        ('new messages in a group not noticed', "self.account.news(chat, top, everybody=True)", "self.account.news(chat, top)", refused(LONG_AGO)),
        ('told the time of the check, not of the reading', "        read = f'since the chat was read here ({self._time(at)})'\n",
         "        read = f'since the chat was read here ({self._time(self.now())})'\n", refused(LONG_AGO)),
        ('first messages not marked', "            if what in NEW and chat.kind == 'person' and m.first != (chat.top == 0):\n", "            if False:\n",
         refused('a first message that is not marked as one')),
        ('refused text accepted', "            if piece in out:\n", "            if False:\n", refused('a long dash')),
        ('invisible characters accepted', "        if out != view.clean(out):\n", "        if False:\n", refused('invisible characters in the text')),
        ('text not cleaned up', "        out = view.tidy(text)\n", "        out = text.strip()\n", AS_THEY_ARE),
        ('unseen stickers accepted', "            if not self.store.has_looked(str(document.id)):\n", "            if False:\n", refused('a sticker nobody has looked at')),
        ('unlabeled stickers accepted', "            if shows is None:\n", "            if False:\n", refused('a sticker without a label')),
        ('sticker label missing in the form', "[document], f'{self.account._emoji(document)} ({shows or item.ref})'.strip()\n", "[document], self.account._emoji(document)\n",
         AS_ASKED),
        ('other people\'s messages edited', "            if what in ('edit', 'unsend') and not found.out:\n", "            if what == 'unsend' and not found.out:\n", refused('editing somebody else\'s message')),
        ('old messages edited', "        if age > datetime.timedelta(hours=47):\n", "        if False:\n",
         'edits: not after 47 hours, and not for pictures'),
        ('pictures edited', " or view.media_kind(m) or not m.message:", ":", 'edits: not after 47 hours, and not for pictures'),
        ('missing message accepted', "            if found is None:\n                raise Refused(f'there is no message", "            if False:\n                raise Refused(f'there is no message",
         refused('a reply to a message that doesn\'t exist')),
        ('words accepted as reactions', "or any(c.isalnum() or c.isspace() for c in item.text)", "", refused('a reaction that is not an emoji')),
        ('no daily limit', "            if new and count >= limits['day']:\n", "            if False:\n", 'limit: messages per day'),
        ('no limit for first messages', "            elif first and firsts >= limits['first_day']:\n", "            elif False:\n", 'limit: first messages per day'),
        ('no limit for links', "            elif link and links >= limits['links_day']:\n", "            elif False:\n", 'limit: messages with a link per day'),
        ('no limit for copies', "            elif len(chats) >= limits['same_text']:\n", "            elif False:\n",
         'limit: the same text to many chats'),
        ('no limit per batch', "        if len(messages) > rules.limits['batch']:\n", "        if False:\n", 'limit: messages in a batch'),
        ('same text twice to one chat', "            elif i.chat.id in chats:\n", "            elif False:\n",
         'limit: the same text twice to one chat within a day'),
        ('same batch sent again', "            if items and any(i.state in STARTED for i in r.items) and self.now() - r.made < 1800 \\\n", "            if False \\\n",
         'limit: the exact same batch again within half an hour'),
        ('held messages block a retry', "            if items and any(i.state in STARTED for i in r.items) and", "            if items and",
         'a held message can be sent after the chat was read again'),
        ('read marks count toward the limit', " and e.get('what') not in QUIET]", "]",
         'read marks and messages that were held back or failed don\'t count toward the daily limit'),
        ('full text missing in the form', "description=label if short != label else None", "description=None", EXACT),
        ('boxes start unchecked', "(bool, Field(True, title=", "(bool, Field(False, title=", EXACT),
        ('strangers not pointed out', "*(['you have never messaged them'] if new else [])", "*()", STRANGER),
        ('approval used twice', "        del self.forms[key]\n", "",
         'an approval works once: sending the same answer again shows a new form'),
        ('approval ignores the quote', "self.about, self.at, self.silent, self.archived, self.seen, self.label()])", "self.at, self.silent, self.archived, self.seen])", LAY_OPEN),
        ('changed messages not mentioned', "                other.append(f'{name} no longer matches the form, so it was not sent')\n", "                pass\n", LAY_OPEN),
        ('approval ignores the sticker', " [m.id for m in self.media], self.numbers,", " self.numbers,", AS_SEEN),
        ('approval ignores what was read', "self.archived, self.seen, self.label()])", "self.archived, self.label()])", AS_SEEN),
        ('quoted message not checked again', "        if item.reply_to:\n", "        if False:\n", CHANGED),
        ('later reading replaces the approved state', "self.account.news(chat, item.seen[0])", "self.account.news(chat, self.store.seen(chat.id)[0])",
         'a chat that is read again while its answer is waiting: a message that came in after approval still holds it back'),
        ('approval never expires', "        if self.now() - r.made > STALE:\n", "        if False:\n",
         'approval lasts an hour: what has not been sent by then is held back'),
        ('marked as read despite skipped messages', " and seen and not skipped:\n", " and seen:\n", OLDER),
        ('form doesn\'t mention skipped messages', "        elif what == 'read' and await self.account.skipped(chat, item.seen[1]):\n", "        elif False:\n", OLDER),
        ('other batches continue', "        self.stop(why)\n        return why\n", "        return why\n", LONG_PAUSE),
        ('running pause not noticed', "        if rest := self._rest():\n            return rest\n", "", LONG_PAUSE),
        ('sent despite a stop', "        if r.stopped:                                           # during a pause,", "        if False:                                               # during a pause,",
         'stopping during a pause Telegram asked for works right away, and the message is not sent'),
        ('stuck connection kept', "            self.account.broken = True\n", "", HUNG),
        ('sent but reported as failed', "        elif item.state not in ('sent', 'deleted', 'scheduled'):\n", "        else:\n",
         'Telegram stops answering after a message was sent: it still counts as sent'),
        ('chat not checked again', "        chat = await self.account.again(chats.get(item.chat.id, item.chat))\n", "        chat = chats.get(item.chat.id, item.chat)\n",
         'a new rule or archiving the chat still counts after approval'),
        ('missing boxes count as checked', "answer.model_dump(exclude_unset=True)", "answer.model_dump()", 'a box the client leaves out counts as unchecked'),
        ('unchecked boxes ignored', "            elif given.get(box) is True:\n", "            else:\n", 'messages the owner unchecks are not sent'),
        ('same names not told apart', " if new or twin else []", " if new else []", 'two people with the same name can be told apart in the form'),
        ('new messages ignored', "theirs if chat.kind == 'person' else 0, own, item.read_at)", "0, own, item.read_at)",
         NEWS),
        ('owner\'s own messages ignored', "theirs if chat.kind == 'person' else 0, own, item.read_at)", "theirs if chat.kind == 'person' else 0, 0, item.read_at)",
         'a message the owner wrote in the meantime holds the answer back'),
        ('rules checked only once', "        why = why_not(rules, chat, item.archived) or await self._changed(r, item, chat)\n", "        why = await self._changed(r, item, chat)\n",
         ON_ITS_WAY),
        ('guard gets an empty list', "                                        if why_not(rules, c, item.archived and c.id == item.chat.id))\n", "                                        if False)\n",
         ON_ITS_WAY),
        ('formatting interpreted', "item.reply_to, item.text, parse_mode=None)", "item.reply_to, item.text, parse_mode='md')",
         'the text is sent exactly as shown: formatting characters are not interpreted'),
        ('marked as read too far', "                    await self.client.send_read_acknowledge(peer, max_id=seen)\n                await", "                    await self.client.send_read_acknowledge(peer, max_id=seen + 9)\n                await",
         PAST),
        ('stays online', "                await self.client(f.account.UpdateStatusRequest(offline=True))\n", "", PAST),
        ('sent not recorded', "        self._end(r, item, 'sent', 'left unread", "        0 and self._end(r, item, 'sent', 'left unread",
         'marking as read fails after a message was sent: it still counts as sent'),
        ('interrupted counts as failed', "            self._end(r, item, 'unknown', f'something went wrong while", "            self._end(r, item, 'failed', f'something went wrong while",
         BROKE),
        ('server error counts as refusal', "        except (errors.ServerError, errors.TimedOutError) as e:", "        except ZeroDivisionError as e:", BROKE),
        ('sending not recorded', "        self._end(r, item, 'sending')\n", "", BROKE),
        ('spam limit forgotten', "            self.store.rest(self.now() + 86400)\n", "", 'Telegram\'s spam limit: everything stops for a day'),
        ('spam limit doesn\'t stop the batch', "self._halt('Telegram limited this account", "str('Telegram limited this account",
         'Telegram\'s spam limit: everything stops for a day'),
        ('long pauses waited out', "                    if turn == 3 or e.seconds > 120:\n", "                    if turn == 3:\n",
         'Telegram asks for a long pause: the batch stops there'),
        ('short pauses fail', "                    await self._wait(r, e.seconds + 1)\n", "                    raise\n",
         'Telegram asks for a short pause: it waits, then sends the message once'),
        ('sending resumes after a restart', "            if entry.get('state') in ('queued', 'sending'):\n", "            if False:\n", RESTART),
        ('interrupted message reported as stopped', "state = 'stopped' if entry['state'] == 'queued' else 'unknown'", "state = 'stopped'", RESTART),
        ('stop takes effect late', "            await self.sleep(min(1.0, seconds))\n            seconds -= 1\n", "            await self.sleep(seconds)\n            seconds = 0\n",
         'stop_sending immediately holds back everything that has not been sent yet'),
        ('no pause within a chat', "        return typing + (self.between(1.5, 3.5) if", "        return typing + (self.between(0, 1) if",
         'pacing: 4 to 10 seconds between chats, 1.5 to 3.5 within one, plus typing time for longer texts'),
        ('wrong sticker sent', "await (self.account.sticker(m.sticker) if", "await (self.account.sticker('cats/1') if", AS_ASKED),
        ('reply_to dropped', "'reply_to': t.InputReplyToMessage(item.reply_to, quote_text=item.quote or None) if item.reply_to else None}", "'reply_to': None}",
         AS_ASKED),
        ('unlabeled sticker not named', "({shows or item.ref})", "({shows})", UNLABELLED),
        ('one bad message is fatal', "            except (Refused, LookupError) as e:\n                left.append((n, m.to, str(e)))\n", "            except LookupError:\n                pass\n", LEFT_OUT),
        ('one refusal by Telegram is fatal', "                left.append((n, m.to, self._plain(e)))\n", "                raise\n", LEFT_OUT),
        ('one unknown address is fatal', "                left.append((n, m.to, 'this chat can\\'t be reached'))\n", "                raise\n", LEFT_OUT),
        ('left out silently', "            asks = '\\n\\nLeft out:\\n' + ", "            '\\n\\nLeft out:\\n' + ", LEFT_OUT),
        ('asked about an empty form', "        if not items:\n            raise Refused('\\n'.join(left), new)\n", "", NOTHING),
        ('same text twice in one batch', "                if i.what == 'text':\n                    same.setdefault(", "                if False:\n                    same.setdefault(", TWICE),
        ('scheduled ones don\'t count', "'sending', 'sent', 'scheduled', 'unknown'}     # what", "'sending', 'sent', 'unknown'}     # what", LATER),
        ('a changed text makes it a new batch', "self.what, self.before or self.text, self.ref", "self.what, self.text, self.ref", EDITS),
        ('form of any size', "            elif (room := room - self._length(i)) < 0 and out:\n", "            elif False:\n", SMALL_FORM),
        ('a later message overtakes', "            elif (room := room - self._length(i)) < 0 and out:\n                why = 'the form is full: send it in the next batch'\n            else:\n                out.append(i)\n",
         "            elif room < self._length(i) and out:\n                why = 'the form is full: send it in the next batch'\n            else:\n                out.append(i)\n                room -= self._length(i)\n",
         SMALL_FORM),
        ('text fields however many', "        change = sum(len(i.text.encode()) + 180 for i in texts) <= room\n", "        change = True\n", SMALL_FORM),
        ('no text fields', "            if change and i in texts:\n", "            if False:\n", EDITS),
        ('new-line symbol ambiguous', " and i.text and BREAK not in i.text]", " and i.text]", SYMBOL),
        ('changed text ignored', "                text = i.text if field is None else view.typed(field.replace(BREAK, '\\n'))\n", "                text = i.text\n", EDITS),
        ('new-line symbol sent', "view.typed(field.replace(BREAK, '\\n'))", "view.typed(field)", EDITS),
        ('emptied text sent anyway', "                if not text and i.text and i.what != 'files':\n", "                if not (text := text or i.text):\n", FIELD),
        ('files need a caption', "                if not text and i.text and i.what != 'files':\n", "                if not text and i.text:\n", FIELD),
        ('changed text can be too long', "                if view.length(text) > most:\n", "                if False:\n", FIELD),
        ('untouched text counts as changed', "                if text != i.text and text != view.typed(i.text):\n", "                if text != i.text:\n", FIELD),
        ('draft forgotten', "                self.store.edited(chat=i.chat.id, to=i.chat.name, before=i.before, after=i.text)\n", "                pass\n", EDITS),
        ('change not mentioned', "'the owner changed the text' if e.get('before') else ''", "''", EDITS),
        ('closed form can be approved', "        if shown is None or not shown.open:\n            raise Refused(", "        if shown is None:\n            raise Refused(", ONE_FORM),
        ('old approval fits a new form', "messages, secrets.token_hex(8), self.now())", "messages, shown.once if shown else secrets.token_hex(8), self.now())", ONE_FORM),
        ('form kept for a day', "KEPT_FOR = 1800 ", "KEPT_FOR = 86400 ", KEEP),
        ('form not kept', "        took, shown.open, shown.at = self.now() - shown.at, False, self.now()\n", "        took, shown.open, shown.at = self.now() - shown.at, False, self.now()\n        del self.forms[key]\n",
         KEEP),
        ('half an hour from the first showing', "        took, shown.open, shown.at = self.now() - shown.at, False, self.now()\n", "        took, shown.open = self.now() - shown.at, False\n", KEEP),
        ('new number every time', "            self.count += shown is None\n            shown = self.forms[key] = Shown(shown.number if shown else self.count,", "            self.count += 1\n            shown = self.forms[key] = Shown(self.count,",
         KEEP),
        ('oldest form shown again', "        return max(found, key=", "        return min(found, key=", KEEP),
        ('wrong form shown again', " if number in (None, x.number)]", "]", KEEP),
        ('not told that nobody saw it', "        elif took < BY_ITSELF:\n", "        elif False:\n", TOLD_HOW),
        ('not told that the owner said no', "        elif how == 'decline':\n", "        elif False:\n", TOLD_HOW),
        ('not told that the client can\'t show it', "        if how == 'unable':\n", "        if False:\n", 'a client that can\'t show the form: nothing is sent'),
        ('guard opens the whole archive', "if why_not(rules, c, item.archived and c.id == item.chat.id))", "if why_not(rules, c, item.archived))", ARCHIVED),
        ('archived not mentioned', ", *(['archived'] if chat.archived else []))", ")", ARCHIVED),
        ('text changed on the way', "f.messages.SendMessageRequest(peer, item.text, **how)", "f.messages.SendMessageRequest(peer, item.text.replace('*', ''), **how)",
         'the text is sent exactly as shown: formatting characters are not interpreted'),
        ('quote dropped', "quote_text=item.quote or None", "quote_text=None", DIRECT),
        ('silent ignored', "'silent': item.silent or None,", "'silent': None,", DIRECT),
        ('any quote accepted', "                if not item.quote or item.quote not in (found.message or '') or view.length(item.quote) > CAPTION_MOST:\n", "                if False:\n", DIRECT),
        ('quote without a message accepted', "        if m.quote and (m.reply_to is None or what not in NEW):\n", "        if False:\n", DIRECT),
        ('send_at ignored', "datetime.datetime.fromtimestamp(item.at, datetime.timezone.utc) if item.at else None,", "None,", LATER),
        ('time missing in the form', "(self.when and f'sends {self.when}', self.silent", "('', self.silent", LATER),
        ('silent missing in the form', ", self.silent and 'no sound') if x)", ",) if x)", LATER),
        ('marked as read before it is sent', " and not item.at and seen and not skipped:\n", " and seen and not skipped:\n", LATER),
        ('scheduled reported as sent', "        if item.at:                                             # nobody", "        if False:                                               # nobody", LATER),
        ('scheduled number taken for one in the chat', "{'at': item.at, 'later': item.ids} if state", "{'at': item.at, 'later': item.ids, 'ids': item.ids} if state", NUMBER),
        ('scheduled without a time of day', "        if ':' not in text:\n", "        if False:\n", TIMES),
        ('scheduled for any time', "        if not self.now() + 60 <= at <= self.now() + YEAR:\n", "        if False:\n", TIMES),
        ('anything can be scheduled', "        if m.send_at and what not in NEW:\n", "        if False:\n", TIMES),
        ('sent after its time', "        if item.at and item.at < self.now() + 20:\n", "        if False:\n", TIMES),
        ('taking back not recorded', "        self.store.log(batch=rid, n=n, state='taken back', why='')\n", "", BACK),
        ('gone, but reported as taken back', "        except errors.BadRequestError:\n            raise Refused('Telegram no longer", "        except ZeroDivisionError:\n            raise Refused('Telegram no longer", BACK),
        ('never list not mentioned', "take it back now)' if never else ''", "take it back now)' if False else ''", BACK),
        ('status doesn\'t wait', "                for r in batches:\n                    await r.done.wait()\n", "                pass\n", WAITS),
        ('files without a description', "        if not shows:\n            raise Refused('say in", "        if False:\n            raise Refused('say in", FILES),
        ('eleven files at once', "        if len(numbers) > 10 or len(set(numbers)) < len(numbers):\n", "        if len(set(numbers)) < len(numbers):\n", FILES),
        ('the same file twice', "        if len(numbers) > 10 or len(set(numbers)) < len(numbers):\n", "        if len(numbers) > 10:\n", FILES),
        ('view-once file passed on', " if n in have and not view.once(have[n]) else ''", " if n in have else ''", FILES),
        ('never label ignored for files', "            if kind in ('sticker', 'gif') and self.store.labels().get(str(have[n].document.id)) == '':\n", "            if False:\n", FILES),
        ('files nobody has looked at', "            if not self.store.has_looked(f'saved/{n}'):\n", "            if False:\n", PHOTO),
        ('mixed albums', "        if len(kinds) > 1 and not any(set(kinds) <= together for together in ALBUMS):\n", "        if False:\n", ALBUM),
        ('caption dropped', "item.text if item.what == 'files' else ''\n", "''\n", PHOTO),
        ('caption on every file', "'' if n else words)", "words)", ALBUM),
        ('caption of any length', "self._text(m.text or '', rules, CAPTION_MOST)", "self._text(m.text or '', rules)", FILES),
        ('another file sent', "            if [getattr(m, 'id', 0) for m in media] != [m.id for m in item.media]:\n", "            if len(media) < len(item.media):\n", PERMISSION),
        ('old permission used', "            item.media = media\n", "", PERMISSION),
        ('typing time for scheduled ones', " if item.what in WORDS and not item.at else 0", " if item.what in WORDS else 0", PACE),
        ('human pace for scheduled ones', " or item.at else self.between(4, 10))", " else self.between(4, 10))", PACE),
        ('other people\'s messages deleted', "            if what in ('edit', 'unsend') and not found.out:\n", "            if what == 'edit' and not found.out:\n",
         refused('deleting somebody else\'s message')),
        ('unsend together with a text', "'reaction', 'mark_read', 'unsend') if getattr(m, k)]", "'reaction', 'mark_read') if getattr(m, k)] or ['unsend']",
         refused('deleting together with a text')),
        ('unsend with a reply', "        if what == 'unsend' and m.reply_to is not None:\n", "        if False:\n", refused('deleting with a reply')),
        ('unsend in Saved Messages', "        if what == 'unsend' and chat.kind == 'self':\n", "        if False:\n", NOT_DELETED),
        ('question doesn\'t mention deleting', "        gone = sum(i.what == 'unsend' for i in items)\n        new, does", "        gone = 0\n        new, does",
         UNSEND),
        ('box doesn\'t mention deleting', "f'{name}: DELETE your message from {self.text} for everybody: \"{self.quoted}\"'", "f'{name}: \"{self.quoted}\"'", UNSEND),
        ('the deleted text is kept', "                item.text = self._time(found.date.timestamp())\n", "                item.text = found.message\n", UNSEND),
        ('deleting counts toward the limit', "QUIET = ('read', 'unsend') ", "QUIET = ('read',) ", DELETED_NOTHING),
        ('nothing was deleted but it says so', "('deleted',) if gone else ('failed',", "('deleted',) if True else ('failed',", DELETED_NOTHING),
        ('deleted but reported as failed', "        elif item.state not in ('sent', 'deleted', 'scheduled'):\n",
         "        elif item.state not in ('sent', 'scheduled'):\n", DELETED_NOTHING),
        ('a refused deletion in Telegram\'s own words',
         "                'MessageDeleteForbidden': 'Telegram does not allow deleting this message for everybody',\n", "", DELETED_NOTHING),
        ('unsend for the owner only', "f.messages.DeleteMessagesRequest([number], revoke=True)", "f.messages.DeleteMessagesRequest([number])", UNSEND),
        ('unsend doesn\'t name a large group', "if isinstance(chat.peer, t.InputPeerChannel) \\\n", "if False \\\n", UNSEND),
        ('a changed message called a reply', "{'edit': 'edits', 'unsend': 'deletes'}.get(item.what, 'replies to')", "{'edit': 'edits'}.get(item.what, 'replies to')",
         NOT_DELETED),
        ('deleting marks as read', "            elif item.what == 'unsend':\n                gone = await self._delete(chat, item.reply_to)\n",
         "            elif item.what == 'unsend':\n                gone = await self._delete(chat, item.reply_to)\n"
         "                await self.client.send_read_acknowledge(peer, max_id=seen)\n", UNSEND),
        ('report doesn\'t mention deleting', ", 'unsend': 'delete the message from'}", "}", UNSEND),
    ],
    'ghostwriter/app.py': [
        ('told that the owner was not asked', "        if asked := hub.outbox.is_open(key):\n", "        if hub.outbox.is_open(key) and (asked := False) or not (asked := False):\n", HELD_OPEN),
        ('nothing shown with a refusal', ":\\n{e}{await came_in(e.new)}')", ":\\n{e}')", HELD_TOO),
        ('nothing shown with an empty form', "checked nothing that can be sent.' + other + await came_in(new)\n", "checked nothing that can be sent.' + other\n", HELD_TOO),
        ('nothing shown for a message that was left out', "            + await came_in(new | hub.outbox.came([found]))\n", "            + await came_in(hub.outbox.came([found]))\n", HELD_TOO),
        ('nothing shown for a message that was held back', "            + await came_in(new | hub.outbox.came([found]))\n", "            + await came_in(new)\n", HELD),
        ('nothing shown in the status', " if on else [])) + await came_in(hub.outbox.came(batches))\n", " if on else []))\n", HELD_UNSHOWN),
        ('the chat shown as it was before', "await page(await hub.account.again(chat), NEWS_MOST", "await page(chat, NEWS_MOST", HELD),
        ('the whole chat shown again', "hub.account.clock() + HEAR_SECONDS / 4, after=top))", "hub.account.clock() + HEAR_SECONDS / 4))", HELD),
        ('an error hides what happened to the batch', "        except Exception as e:\n            print(f'what came in", "        except TimeoutError as e:\n            print(f'what came in", HELD_UNSHOWN),
        ('not told that something could not be shown', "            out.append('(some of what came in could not be shown: use read_chats)')\n", "", HELD_UNSHOWN),
        ('a gap where there is none', "            hub.store.saw(chat.id, after if whole else low, top)\n", "            hub.store.saw(chat.id, low, top)\n", HELD),
        ('a gap that goes unnoticed', "            hub.store.saw(chat.id, after if whole else low, top)\n", "            hub.store.saw(chat.id, after, top)\n", HELD_FORTY),
        ('waits for every batch', "if batch in (None, r.id)]\n", "]\n", ONE_BATCH),
        ('waits longer than a call may take', "        await hub.outbox.idle(min(wait, IDLE_MOST), batches)\n", "        await hub.outbox.idle(wait, batches)\n", ONE_BATCH),
        ('the batch is ignored', "hub.outbox.report(batch, hours, marks)", "hub.outbox.report(None, hours, marks)", ONE_BATCH),
        ('read here but still in inbox', " for key, x in moved.items() if not known(x[0], x[2])}:\n", " for key, x in moved.items()}:\n", MOVED),
        ('scheduled messages missing in inbox', "        if fresh := {key: x for key, x in moved.items() if not known(x[0], x[2])}:\n", "        if fresh := {}:\n", MOVED),
        ('not told that it was read here', "{\", read here\" if known(c, m) else \"\"}'\n", "'\n", MOVED),
        ('our own answer makes it look unread', "{\", read here\" if known(c, m) else \"\"}'\n", "{\", read here\" if known(c) else \"\"}'\n", MOVED),
        ('hidden chats shown with scheduled messages', "                    if c and hub.account.shown(c) and (m := ", "                    if c and (m := ", MOVED),
        ('inbox waits for the check', "            async with asyncio.timeout(MOVED_WAIT):\n", "            async with asyncio.timeout(None):\n", MOVED_LATE),
        ('a pause breaks inbox', "        with contextlib.suppress(errors.RPCError, ConnectionError, TimeoutError):", "        with contextlib.suppress(ConnectionError, TimeoutError):", MOVED_LATE),
        ('no status without Telegram', "        with contextlib.suppress(errors.RPCError, ConnectionError, TimeoutError):", "        with contextlib.suppress(errors.RPCError, TimeoutError):", MOVED_LATE),
        ('inbox doesn\'t say what it could not check', "could not be checked for that: ask again in a minute)'] if left else []\n",
         "could not be checked for that: ask again in a minute)'] if False else []\n", MOVED_LATE),
        ('the status doesn\'t say what it could not check', "could not be checked for new ones: ask again in a minute)'] if left else [])\n",
         "could not be checked for new ones: ask again in a minute)'] if False else [])\n", MOVED_LATE),
        ('checked but counted as unchecked', "                    del left[key]\n", "", MOVED),
        ('own messages count as read', "        if only_owner or LOCAL_CALL.get() or end or begin and not found:\n", "        if LOCAL_CALL.get() or end or begin and not found:\n",
         'only the newest messages count as read here: not an older page, and not a list of the owner\'s own'),
        ('older pages count as read', "        if before:\n            hub.store.saw_older(", "        if False:\n            hub.store.saw_older(",
         'only the newest messages count as read here: not an older page, and not a list of the owner\'s own'),
        ('notes can pass for our lines', "    return view.clean(text).strip().replace('\\n', '\\n    | ')\n", "    return view.clean(text).strip()\n", NOTES),
        ('notes on hidden chats shown', " and not rules.is_hidden(int(k), p['name'])}", "}", NOTES),
        ('long chat left out completely', "            if len(block) <= room or not alone or len(found) < 2:\n", "            if True:\n",
         TOO_MUCH),
        ('size limit ignored', "        if len(block) > room:\n", "        if False:\n", TOO_MUCH),
        ('old messages count as news', "        told.update({} if told else {c.id: c.top for c in now.values()})\n", "", BETWEEN),
        ('news between calls lost', "        told.update({} if told else {c.id", "        told.update({c.id", BETWEEN),
        ('reading on the server counts', "        if only_owner or LOCAL_CALL.get() or end or begin and not found:\n", "        if only_owner or end or begin and not found:\n", LOCAL_CALL),
        ('listing on the server counts', "        if not LOCAL_CALL.get():\n            hub.told", "        if True:\n            hub.told", LOCAL_CALL),
        ('waiting on the server uses up news', "        told = dict(hub.told) if LOCAL_CALL.get() else hub.told\n", "        told = hub.told\n", LOCAL_CALL),
        ('stickers viewed on the server count', "        if not LOCAL_CALL.get():\n            hub.store.looked(n for", "        if True:\n            hub.store.looked(n for",
         LOCAL_CALL),
        ('read messages reported again', " and c.is_unread and not known(c)\n", " and c.is_unread\n", BETWEEN),
        ('every group reported', "                    and (c.mentions or c.kind", "                    and (True or c.kind", BETWEEN),
        ('muted chats reported', "                    and not c.muted and hub.account.shown(c)", "                    and hub.account.shown(c)",
         WAITING),
        ('never list reported', "hub.account.shown(c) and not why_not(rules, c)\n", "hub.account.shown(c)\n", WAITING),
        ('owner\'s own messages reported', "c.kind == 'person' and not (c.last and c.last.out))]", "c.kind == 'person')]", WAITING),
        ('only_new does nothing', "                 and not (only_new and known(c))]\n", "                 ]\n",
         'inbox with only_new: chats with something that has not been read here yet'),
        ('look skips voice messages', "            if not remark and view.media_kind(m) == 'voice' or op == 'frames'", "            if op == 'frames'",
         UNHEARD),
        ('look transcribes view-once voice', "            if not remark and view.media_kind(m) == 'voice'", "            if view.media_kind(m) == 'voice'",
         VANISH),
        ('videos not transcribed', " or op == 'frames' and view.media_kind(m) != 'gif':\n", ":\n", IN_VIDEOS),
        ('GIFs transcribed', " and view.media_kind(m) != 'gif':\n", ":\n", IN_VIDEOS),
        ('video fetched twice', "hub.account.hear(m, blob)", "hub.account.hear(m)", IN_VIDEOS),
        ('one transcript takes all the room', "HEARD_MOST // len(messages)", "HEARD_MOST", IN_VIDEOS),
        ('a minute per chat', "found, rules.tz, listen, after)", "found, rules.tz, hub.account.clock() + HEAR_SECONDS, after)", NEWEST),
        ('declining counts as approval', "        if not isinstance(answer, AcceptedElicitation):\n", "        if False:\n",
         'declining, closing the form, or a broken answer: nothing is sent'),
        ('client without forms asked anyway', "        if able is None or (able.form is None and able.url is not None):\n", "        if False:\n",
         'a client that can\'t show the form: nothing is sent'),
        ('sent without asking', "        return Elicit(*form)\n", "        return AcceptedElicitation(data=form[1](**{k: x.default for k, x in form[1].model_fields.items()}))\n",
         EXACT),
        ('missing rules ignored', "        if rules is None:\n            raise ToolError(f'nothing is shown or sent", "        if False:\n            raise ToolError(f'nothing is shown or sent",
         'without a valid rules.json nothing is shown and nothing is sent'),
        ('Saved Messages read', "            if chat.kind == 'self':\n                raise ToolError('the owner\\'s Saved Messages can\\'t be read here')\n", "",
         HIDDEN),
        ('all stickers shown', "        found = [x for x in found if x[3] is not None and fits(x[1], x[3])]\n", "        found = [(r, e, n, s or '') for r, e, n, s in found if fits(e, s or '')]\n",
         'stickers and GIFs: only the ones that can be sent are listed, with their labels'),
        ('unlabeled ones not mentioned', "        note = f'{new} have no", "        note = '' and f'{new} have no",
         'stickers and GIFs: only the ones that can be sent are listed, with their labels'),
        ('any word matches', "            if wanted:\n                return all(", "            if wanted:\n                return any(",
         'stickers: search works across all packs, by word beginnings or emoji'),
        ('parts of words match', "any(h.startswith(w) for h in words(shows))", "any(w in h for h in words(shows))",
         'stickers: search works across all packs, by word beginnings or emoji'),
        ('emoji search broken', "            return not find or emoji", "            return True or emoji",
         'stickers: search works across all packs, by word beginnings or emoji'),
        ('empty cells count as looked at', "in zip(part, blobs) if blob)", "in zip(part, blobs))", UNDRAWN),
        ('sending declared as reading', "    sends = ToolAnnotations(read_only_hint=False, destructive_hint=True,", "    sends = ToolAnnotations(read_only_hint=True, destructive_hint=False,",
         DECLARED),
        ('labels asked for without need', "        new = 0 if rules.any_sticker else sum(", "        new = sum(", UNLABELLED),
        ('reading up to a day counts as read', "LOCAL_CALL.get() or end or begin and not found:\n", "LOCAL_CALL.get() or begin and not found:\n", MORE),
        ('finding nothing counts as read', "LOCAL_CALL.get() or end or begin and not found:\n", "LOCAL_CALL.get() or end:\n", MORE),
        ('older messages count as read', "        whole = whole and not begin  ", "        whole = whole  ", MORE),
        ('not told that there is more', " if begin and found and not whole else []\n", " if False else []\n", MORE),
        ('changes in hidden chats shown', " if not rules.is_hidden(e['chat'], e['to'])]", "]", EDITS),
        ('changed drafts not shown', "        if changed:\n", "        if False:\n", EDITS),
        ('notes of any length', " if sum(len(p['note']) for p in some.values()) > NOTES_MOST else 9999", " if False else 9999", ALL_NOTES),
        ('notes cut for no reason', " if sum(len(p['note']) for p in some.values()) > NOTES_MOST else 9999", "", ALL_NOTES),
        ('left-out drafts not mentioned', "            more += [f'(not shown: {drafted} drafted here)'] if drafted else []\n", "", DRAFTED),
        ('drafts not marked in search', "drafted=hub.account.drafted(c, m))", "drafted=False)", DRAFTED),
        ('files viewed on the server count', "        if not LOCAL_CALL.get():\n            hub.store.looked(seen)", "        if True:\n            hub.store.looked(seen)", LOCAL_CALL),
        ('not told what was left out', "[f'not sent: {x}' for x in left] + other)", "other)", LEFT_OUT),
        ('form lost after an approval', "            hub.outbox.closed(key, 'refused')\n", "            pass\n", USED_UP),
        ('missing pictures not named', "        missing = [r for (r, *_), blob in zip(part, blobs) if blob is None]\n", "        missing = []\n", EMPTY_CELL),
        ('one stuck picture blocks the page', "timeout=PICTURES_WAIT)", "timeout=None)", EMPTY_CELL),
        ('all saved files at once', "        part, seen = found[-10:], []\n", "        part, seen = found, []\n", SAVED),
        ('not told about older files', "shows older ones' if len(found) > 10 else '')", "shows older ones' if False else '')", SAVED),
        ('other saved messages not counted', "not shown: {others}' if others else '')", "not shown: {others}' if False else '')", SAVED),
        ('a file that didn\'t open counts as seen', "            if picture or view.media_kind(m) in ('file', 'audio', 'voice'):", "            if True or view.media_kind(m) in ('file', 'audio', 'voice'):", SAVED),
        ('status doesn\'t wait', "        await hub.outbox.idle(min(wait, IDLE_MOST), batches)\n", "", WAITS),
        ('not told that something is still being sent', " still being sent: ask again'] if on else [])", " still being sent: ask again'] if False else [])", WAITS),
        ('range that ends before it begins', "    if begin and end and begin >= end:\n", "    if False:\n", DATED),
        ('archived chats shown as refused', "    if why := why_not(rules, chat, archived=True):\n", "    if why := why_not(rules, chat):\n", ARCHIVED),
        ('promises missing in inbox', "        out = promises(rules)\n", "        out = []\n", PROMISES),
        ('promises missing in owner_notes', "        if found := promises(rules):\n", "        if found := []:\n", PROMISES),
        ('promises without a date first', "key=lambda p: (not p['due'],", "key=lambda p: (bool(p['due']),", PROMISES),
        ('promises not sorted',
         "        found.sort(key=lambda p: (not p['due'], rules.moment(p['due'], end=True).timestamp() if p['due'] else p['n']))\n", "", PROMISES),
        ('promises to hidden chats shown', "        found = [p for p in hub.store.lists['promises'] if not rules.is_hidden(p['chat'], p['to'])]\n",
         "        found = [*hub.store.lists['promises']]\n", PROMISES),
        ('a promise to a hidden chat taken off', "(kept is None or rules.is_hidden(kept['chat'], kept['to']))", "kept is None", PROMISES),
        ('overdue not mentioned', "{\"OVERDUE, it was due\" if end <= now else \"due\"}", "due", PROMISES),
        ('due today counts as overdue', "    at, end = rules.moment(due), rules.moment(due, end=True)\n", "    at = end = rules.moment(due)\n", PROMISES),
        ('the time of a promise is missing', "{f\" {at:%H:%M}\" * (\":\" in due)}'\n", "'\n", PROMISES),
        ('the year of a promise is missing', "f'{at:%a %d %b}{f\" {at:%Y}\" * (at.year != now.year)}'", "f'{at:%a %d %b}'", PROMISES),
        ('an empty text removes the note', "            text = None                                         # a client", "            pass                                                # a client",
         FITS),
        ('a date without a promise', " or due and not promise:", ":", FITS),
        ('nothing to save is accepted', "        if not more and text is None or due and not promise:\n", "        if due and not promise:\n", FITS),
        ('a promise to nobody', "        if chat is None and (promise or done is not None or nudge is not None):\n",
         "        if chat is None and (done is not None or nudge is not None):\n", FITS),
        ('done with nobody', "        if chat is None and (promise or done is not None or nudge is not None):\n", "        if chat is None and promise:\n", FITS),
        ('done with a group', "        if found and found.kind != 'person' and (done is not None or nudge is not None):\n", "        if False:\n", FITS),
        ('a date that makes no sense is noticed too late', "            rules.moment(due)                                   # one that",
         "            pass                                                # one that", FITS),
        ('no limit on promises', "        if promise and len(hub.store.lists['promises']) >= PROMISES_MOST:\n", "        if False:\n", FITS),
        ('done with something nobody has read', "        if done and not (found.last and found.last.out) and found.top > max(", "        if False and found.top > max(",
         DONE_WITH),
        ('only what the owner read counts', "found.top > max(found.read_to, (hub.store.seen(found.id) or (0,))[0]):", "found.top > found.read_to:", DONE_WITH),
        ('only what was read here counts', "found.top > max(found.read_to, (hub.store.seen(found.id) or (0,))[0]):",
         "found.top > (hub.store.seen(found.id) or (0,))[0]:", DONE_WITH),
        ('done with an old state of the chat', "hub.account.find(chat, fresh=bool(done))", "hub.account.find(chat)", DONE_WITH),
        ('done but still on the unread list', "        found = [c for c in found if c not in done]\n", "", DONE_WITH),
        ('done chats missing without a word', "                + (f', and {len(done)} more that the owner is done with' if done else '')\n", "", DONE_WITH),
        ('done chats missing from every list', "        done = [] if everything else [c for c in found", "        done = [c for c in found", DONE_WITH),
        ('seen by a group', "        if chat.kind != 'person' or not m or not m.out or m.action:\n", "        if not m or not m.out or m.action:\n", SEEN),
        ('a call was seen', "or not m.out or m.action:\n", "or not m.out:\n", SEEN),
        ('their own message was seen', "        if chat.kind != 'person' or not m or not m.out or m.action:\n", "        if chat.kind != 'person' or not m or m.action:\n",
         SEEN),
        ('everything was seen', "        return ', seen' if m.id <= chat.seen_to else ', not seen yet'\n", "        return ', seen'\n", SEEN),
        ('the newest one is never seen', "', seen' if m.id <= chat.seen_to", "', seen' if m.id < chat.seen_to", SEEN),
        ('a call is the owner\'s last message', "if m.out and m.action is None), None)", "if m.out), None)", SEEN),
        ('seen on an older page', "        if seen(chat, own) and found[-1].id >= chat.top:", "        if seen(chat, own):", SEEN),
        ('the ones not to be nudged are not named', "        if left := [f'{view.named(x)} (id {k})'", "        if left := [] and [f'{view.named(x)} (id {k})'",
         GONE_QUIET),
        ('chats that are not counted yet not mentioned', "                    + (f'; {left} more chats are not counted yet: ask again in a minute' if left else '')]\n",
         "                    ]\n", COUNTING),
        ('read marks count as messages of today', " and e.get('what') not in QUIET for e in", " for e in",
         'read marks and messages that were held back or failed don\'t count toward the daily limit'),
        ('what is new is not mentioned', "        out += [f'## New here since {day}\\n{text}' for day, text in new_here(rules, news.NOTES_DAYS)]\n", "", WHATS_NEW),
        ('new in inbox for a month', "new_here(rules, news.INBOX_DAYS)[:1]", "new_here(rules, news.NOTES_DAYS)[:1]", WHATS_NEW),
        ('new forever', "                if hub.store.now() - at < days * 86400]\n", "                if at]\n", WHATS_NEW),
    ],
    'ghostwriter/news.py': [
        ('an argument that does not exist', "nudge=true puts them back", "write_note(poke=true) puts them back", WHATS_EXISTS),
        ('a tool that does not exist', "for chats that don't have that tool", "for chats that don't have gone_missing", WHATS_EXISTS),
        ('a field that does not exist', '"to": "name", "unsend": 5005}', '"to": "name", "take_back": 5005}', WHATS_EXISTS),
    ],
    'ghostwriter/doors.py': [
        ('local calls not marked as local', "        local_call = LOCAL_CALL.set(True)\n", "        local_call = LOCAL_CALL.set(False)\n", LOCAL_CALL),
        ('two tokens accepted', "        one, = (value for name, value in headers if name.lower() == b'cf-access-jwt-assertion')\n", "        one = [value for name, value in headers if name.lower() == b'cf-access-jwt-assertion'][-1]\n",
         'remote access: a request with two tokens is refused, no matter whose they are'),
        ('tokens for other apps accepted', "        return self.app_id in (audience if isinstance(audience, list) else [audience]) \\\n            and", "        return",
         DOOR),
        ('tokens from other teams accepted', "            and claims.get('iss') == f'https://{self.team}.cloudflareaccess.com' \\\n", "", DOOR),
        ('expired tokens accepted', "            and isinstance(end, (int, float)) and end > self.now() \\\n", "", DOOR),
        ('other people\'s tokens accepted', "            and self.known(str(claims.get('email') or '')) == self.owner\n", "            and bool(claims.get('email'))\n",
         DOOR),
        ('no token needed', "        if scope['type'] == 'http' and not self.may(", "        if False and not self.may(", DOOR),
        ('missing settings accepted', "        if not (team and app_id and owner):\n", "        if False:\n", SETTINGS),
        ('sending through the local port', "        if name not in LOCAL:\n", "        if False:\n",
         'the local port can read, but can\'t send or save notes'),
        ('always healthy', "200 if well else 503", "200", 'health check: 200 while healthy, 503 if not, and no other page next to it'),
        ('any hostname accepted', "allowed_hosts=[host]", "allowed_hosts=[host, '127.0.0.1:*']", HTTP),
        ('signature not checked', "'verify_exp': False, 'verify_aud'", "'verify_signature': False, 'verify_exp': False, 'verify_aud'", UNSIGNED),
        ('signature check silently off', "None if keys == 'tunnel' else", "None if keys in ('', 'tunnel') else", SETTINGS),
        ('missing hostname accepted', "    if not host:\n", "    if False:\n", SETTINGS),
        ('long lines break it', "one, path, limit=LINE_MOST)", "one, path)", NEARBY),
    ],
    'ghostwriter/keys.py': [
        ('unreadable keys wipe the old ones', "            if (at := os.stat(self.path).st_mtime_ns) != self.at:\n", "            if (at := os.stat(self.path).st_mtime_ns) != self.at:\n                self.have = {}\n",
         UNSIGNED),
        ('new keys not noticed', "!= self.at:", "!= self.at and not self.have:", UNSIGNED),
        ('any answer accepted', "        jwt.PyJWKSet.from_dict(json.loads(text))                # raises an error if there is no key in it\n", "", FRESH),
        ('keys readable by everybody', "0o640)", "0o644)", FRESH),
        ('one failure is fatal', "        except (OSError, http.client.HTTPException, ValueError, AttributeError, jwt.PyJWTError) as e:\n", "        except ZeroDivisionError as e:\n",
         FRESH),
    ],
    'ghostwriter/media.py': [
        ('any answer accepted as an image', "    if not picture.startswith(b'\\xff\\xd8\\xff'):", "    if False:", NOT_TRUSTED),
        ('pixel limit ignored', "    if picture.width * picture.height > PIXELS:", "    if False:",
         'an image with too many pixels is not opened, long before the library itself would refuse it'),
        ('size budget ignored', "            if file.tell() <= budget:\n", "            if True:\n", PICTURES),
        ('one broken cell is fatal', "        except Exception:                                       # a file that can't be opened leaves an empty cell\n", "        except ZeroDivisionError:\n",
         PICTURES),
    ],
    'ghostwriter/worker.py': [
        ('answers of any size accepted', "                if not 0 <= back['size'] <= most:", "                if back['size'] < 0:", NOT_TRUSTED),
        ('worker\'s error passed on unfiltered', "raise Failed(re.sub('[^ -~]', '', str(back['error']))[:100])", "raise Failed(str(back['error']))", NOT_TRUSTED),
        ('one failure is fatal', "        except Exception as e:                                  # whatever a file or caller does, the next one still gets served\n", "        except ZeroDivisionError as e:\n",
         WORKER),
        ('socket open to everybody', "    os.umask(0o007)", "    os.umask(0o000)", PICTURES),
        ('slow process never killed', "            process.kill()\n            await process.wait()\n", "            pass\n", ENDED),
        ('no memory limit', "    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))\n", "", ENDED),
        ('broken file counts as empty', "    if process.returncode != 0 or not out:\n", "    if False:\n", WORKER),
    ],
    'ghostwriter/speech.py': [
        ('cut transcript not mentioned', " * bool(head.get('more'))", " * 0", QUARTER),
        ('last samples lost', "itertools.chain(opened.decode(audio=0), [None])", "opened.decode(audio=0)", EAR),
        ('no answer for silent files', "    for part in parts(sound) if len(sound) else ():\n", "    for part in parts(sound):\n", EAR),
        ('cut at the loudest moment', "int(loud.argmin())", "int(loud.argmax())", QUIET),
        ('cut inside a word', "np.convolve(loud, np.ones(3), 'valid')", "loud[1:-1]", QUIET),
        ('cut only once', "    while len(sound) > most:\n", "    if len(sound) > most:\n", QUIET),
        ('transcribed for nobody', "        if gone():\n", "        if False:\n", NOBODY),
        ('blanks count as words', "            if piece != self.none:\n                said", "            if True:\n                said", PIECES),
        ('state not carried over', "                one, two, here = new_one, new_two, here + 1\n", "                here += 1\n", PIECES),
        ('blanks change the state', "            if piece != self.none:\n                said", "            one, two = new_one, new_two\n            if piece != self.none:\n                said",
         PIECES),
        ('step sizes ignored', "at + max(step, 1), 0", "at + 1, 0", PIECES),
        ('special tokens kept', " if not p.startswith('<'))", ")", PIECES),
        ('only three pieces per step', "or here == 10:", "or here == 3:", TEN),
        ('short audio not padded', "        sound = np.pad(sound, (0, max(0, RATE - len(sound))))", "        #", TEN),
        ('padding transcribed', "min(long[0], found.shape[2])", "found.shape[2]", TEN),
        ('wrong checksum accepted', "        if have.hexdigest() != want:\n", "        if False:\n", MODEL),
        ('downloaded every time', "                if hashlib.file_digest(file, 'sha256').hexdigest() == want:\n", "                if False:\n", MODEL),
        ('wrong file kept', "            os.unlink(f'{path}.new')\n", "", MODEL),
    ],
    'ghostwriter/login.py': [
        ('login readable by everybody', "        os.chmod(new, 0o600)\n        os.replace", "        os.chmod(new, 0o644)\n        os.replace", REPLACED),
        ('app.json readable by everybody', "            os.chmod(file.fileno(), 0o600)                      # also if it was there before\n", "", REPLACED),
        ('code shown on screen', "(text := getpass.getpass(question))", "(text := input(question))", LOGIN),
        ('temporary files left behind', "        for left in (new, f'{new}-journal'):\n", "        for left in ():\n", LOGIN),
        ('short problem counts as logged out', "    except (errors.UnauthorizedError, errors.AuthKeyError):\n        return False\n", "    except errors.RPCError:\n        return False\n",
         'only a refused login counts as ended, not a short problem at Telegram'),
        ('connection closed twice', "        if not closed:\n            await tg.disconnect()\n", "        await tg.disconnect()\n", LOGIN),
        ('ended login not replaced', "    if os.path.exists(SESSION) and await still_valid():\n", "    if os.path.exists(SESSION):\n", REPLACED),
        ('no terminal needed', "    if not sys.stdin.isatty():\n", "    if False:\n",
         'login needs a terminal, and an unknown command shows the usage'),
        ('empty code accepted', '        while not (text := getpass.getpass(question)).strip():  # just Enter: the library would take it as "send me a new code"\n            pass\n',
         "        text = getpass.getpass(question)\n", LOGIN),
        ('copied login left behind', "        for left in (copy, f'{copy}-journal'):\n", "        for left in ():\n", PROVE),
    ],
    'ghostwriter/server.py': [
        ('new login not noticed', "                if now != have or broken:\n", "                if have == 0 or broken:\n", LOGIN),
        ('stuck connection kept', "                if now != have or broken:\n", "                if now != have:\n",
         'a message gets stuck: the server drops that connection and opens a new one that can send again'),
        ('pauses not logged', "                print(f'telegram: asked for a pause of {record.args[1]} s ({guard.asking.get()})', flush=True)\n", "                pass\n",
         PAUSE),
        ('values in the log', "        text = str(record.msg).split('\\n')[0][:150] if record.args else ''", "        text = record.getMessage()",
         'the library\'s own log messages are printed without the values in them'),
        ('stop signal ignored', "        asyncio.get_running_loop().add_signal_handler(sign, stop.set)\n", "        pass\n", HTTP),
        ('socket open to everybody', "    os.umask(0o077)\n", "    os.umask(0o022)\n", NEARBY),
    ],
    'ghostwriter/__main__.py': [
        ('a refusal crashes it', "    except urllib.error.HTTPError as e:\n        return False, json.load(e)\n", "", HTTP),
        ('end of input not passed on', "            door.shutdown(socket.SHUT_WR)\n", "", NEARBY),
        ('stop signal ignored', "    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, sys.exit)\n", "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n",
         'the workers and the key updater stop when told to: a container\'s first process has to handle that itself'),
        ('large libraries always loaded', "from . import paths\n", "from . import login, paths\n", SMALL),
    ],
    'ghostwriter/extras.py': [
        ('one way of reading left out', "('left_on_read', {}),\n", "\n", PROVE),
        ('voice tried without a speech worker', " and (m.video_note or speech.here()):\n", ":\n", PROVE),
        ('changed read marks ignored', "    if marks or fewer or heard or", "    if heard or", PROVE),
        ('played mark ignored', " or heard or seen", " or seen", PROVE),
        ('last seen ignored', " or seen != seen_after:\n", ":\n", PROVE),
    ],
}


def one(job):
    script, (name, old, new, check), folder = job
    with open(os.path.join(HERE, '..', script), encoding='utf-8', newline='') as file:
        text = file.read()
    if text.count(old) != 1 or old == new:
        return name, 'BROKEN', f'the text to change is there {text.count(old)} times'
    place = os.path.join(folder, re.sub(r'\W', '_', script + name))
    os.makedirs(place)
    copy = os.path.join(place, os.path.basename(script))
    with open(copy, 'w', encoding='utf-8', newline='') as file:
        file.write(text.replace(old, new))
    try:
        out = subprocess.run([sys.executable, 'checks.py', copy], cwd=HERE, capture_output=True, text=True, timeout=110,
                             env={**os.environ, 'ONLY': check, 'JOBS': '1'}).stdout
    except subprocess.TimeoutExpired:
        return name, 'HUNG', check
    if f'FAIL {check}\n' in out:
        return name, 'killed', ''
    return name, 'SURVIVED' if f'ok   {check}\n' in out else 'BROKEN', check if f'ok   {check}\n' in out else 'no such check ran: ' + out[-200:]


def main():
    ask = argparse.ArgumentParser(description='Breaks the code in one place at a time. The check named for it has to fail.')
    ask.add_argument('-j', type=int, default=1, metavar='N', help='how many to run in parallel')
    ask.add_argument('--part', default='1/1', metavar='K/N', help='every Nth one, starting with the Kth')
    ask.add_argument('names', nargs='*', help='only the ones with one of these in the file or name')
    args = ask.parse_args()
    part, parts = map(int, args.part.split('/'))
    folder = tempfile.mkdtemp(prefix='ghostwriterbreaks-')
    work = [(s, m, folder) for s, some in MUTANTS.items() for m in some if not args.names or any(a in f'{s} {m[0]}' for a in args.names)]
    work, tally = work[part - 1::parts], {}
    try:
        with concurrent.futures.ThreadPoolExecutor(args.j) as pool:
            for (script, _, _), (name, how, why) in zip(work, pool.map(one, work)):
                tally[how] = tally.get(how, 0) + 1
                print(f'{how:9}{script}: {name}' + (f' ({why})' if why else ''), flush=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print('== ' + (', '.join(f'{n} {how}' for how, n in tally.items()) or 'no match'))
    return 0 if set(tally) == {'killed'} else 1


if __name__ == '__main__':
    sys.exit(main())
