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
KNOWN = 'guard: out of all Telegram requests 27 can read, 7 can send, 8 can sign in, and every other one is refused'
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
LOCAL_CALL = 'what is looked at on the server itself doesn\'t count as read by the client, and doesn\'t use up its news'
STRICT = 'rules: anything unknown or misspelled is an error, never silently ignored'
UNSIGNED = 'remote access: a token Cloudflare did not sign is refused, and new keys are used as soon as they arrive'
SETTINGS = 'remote access: it refuses to start without its settings, and checks signatures unless told that the tunnel does'
FRESH = 'Cloudflare\'s keys are refreshed regularly, readable only by the group, and a bad answer leaves the old ones in place'
NEARBY = 'a local client over stdio: reading, the approval form, and two clients at once'
PROVE = 'prove: reads chats, transcribes a voice message that was not played yet, and reports any change Telegram noticed'
MODEL = 'get-model: every file is verified, a wrong one is not kept, and files that are already there are skipped'
ALONE = 'without a speech worker voice messages are not fetched, and look says why there is no transcript'
UNLABELLED = 'stickers and GIFs without a label can only be sent with "stickers": "all", and an empty label still means never'
SMALL = 'stdio without a running server says so, and the small commands don\'t load the large libraries'


def refused(what):
    return f'refused before the form is shown: {what}'


MUTANTS = {
    'ghostwriter/guard.py': [
        ('Telegram may transcribe', "    f.stories.GetStoriesByIDRequest,\n", "    f.stories.GetStoriesByIDRequest, f.messages.TranscribeAudioRequest,\n",
         KNOWN),
        ('showing as online allowed', "        if request.offline is not True:\n", "        if False:\n", 'guard: the account is never shown as online'),
        ('sending outside a batch', "    if not _sending.get():\n", "    if False:\n", GUARD),
        ('refused chats allowed', "    if to in refused:\n", "    if False:\n", GUARD),
        ('missing refused list ignored', "    if refused is None:\n", "    if False:\n", GUARD),
        ('requests without a chat allowed', "    if to is None:\n", "    if False:\n", GUARD),
        ('wrapped requests not unwrapped', "    while isinstance(request, WRAPPERS):", "    while False:",
         'guard: a wrapped request is judged by what is inside'),
        ('unknown requests allowed', "    if kind not in SENDING:\n", "    if False:\n", KNOWN),
        ('anyone may sign in', "    if signing and kind in SIGNING:\n", "    if kind in SIGNING:\n", KNOWN),
        ('deleting counts as reading', "f.messages.GetSavedGifsRequest,", "f.messages.GetSavedGifsRequest, f.messages.DeleteHistoryRequest,", KNOWN),
        ('marking as read counts as reading', "    f.account.GetNotifySettingsRequest,\n", "    f.account.GetNotifySettingsRequest, f.messages.ReadHistoryRequest,\n",
         KNOWN),
        ('only the first request checked', "        for r in (request if utils.is_list_like(request) else (request,)):\n            check(r,", "        for r in (request[:1] if utils.is_list_like(request) else (request,)):\n            check(r,",
         'guard: every request in a list is checked before any of them is sent'),
        ('pauses waited out while sending', "        return 0 if _hurried.get() else self._flood_sleep_threshold\n", "        return self._flood_sleep_threshold\n",
         PAUSE),
        ('pauses never waited out', "        return 0 if _hurried.get() else self._flood_sleep_threshold\n", "        return 0\n", PAUSE),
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
        ('archived chats messaged', "    if chat.archived:\n", "    if False:\n", refused('an archived chat')),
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
        ('names can pass for lines', "if ':' in name or '|' in name or skeleton", "if skeleton", NAMES),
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
        ('daily limit never resets', "in self._sent.items() if entry['t'] >= since}", "in self._sent.items()}", 'limit: messages per day'),
        ('gaps ignored', "        if old_top and low <= old_top:", "        if old_top:", STRETCH),
        ('any older page counts', "        if top and before >= old_low:\n", "        if top:\n", STRETCH),
        ('short pause replaces a long one', "max(until, self.state.get('rest_until', 0))", "until", LONG_PAUSE),
        ('old log lines never forgotten', "        while (oldest := next(iter(self._sent)))[0] != entry['batch'] and", "        while (oldest := next(iter(self._sent)))[0] == 0 and",
         KEPT),
        ('old log lines loaded again', "                    if entry['t'] >= since:\n", "                    if True:\n", KEPT),
    ],
    'ghostwriter/account.py': [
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
        ('hidden chats found by search', "            if m.chat is None or not self.shown(where := self._chat(m.chat)):", "            if m.chat is None or not (where := self._chat(m.chat)):",
         HIDDEN),
        ('upgraded hidden group shown', "            if new and not self.shown(", "            if False and not self.shown(",
         'a hidden group stays hidden in search after it was upgraded to a large one'),
        ('own messages filtered by Telegram', "        if chat.kind in ('group', 'channel'):\n", "        if True:\n",
         'the owner\'s own messages in a one-on-one chat are found no matter how far back, in search too'),
        ('group not filtered by Telegram', "        options = {'from_user': 'me'} if chat.kind == 'group' else {}\n", "        options = {}\n",
         'in a group only a new message by the owner holds an answer back'),
        ('asked about every time', "            self._wrote.add(chat.id)\n", "            return True\n", STRANGER),
        ('everybody counted as known', "        return chat.wrote or chat.id in self._wrote\n", "        return True\n", STRANGER),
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
        ('our own messages count as news', "        found = [m for m in found if m.id not in ours and m.action is None]\n", "",
         'two messages to one person are sent in order: the first does not hold back the second'),
        ('older unread messages not mentioned', "        if new < chat.unread and messages and messages[-1].id >= chat.top:\n", "        if False:\n",
         'read_chats: the unread messages plus four before them, at least twelve, at most sixty'),
        ('fetched without a worker', "            speech.must_be_here()\n", "", ALONE),
    ],
    'ghostwriter/outbox.py': [
        ('wrong names accepted', "        if ' '.join(m.to.split()).strip('\"').casefold() != chat.name.casefold():\n", "        if False:\n",
         refused('a wrong name')),
        ('chats answered without reading', "            raise Refused('read the chat first, then answer')\n", "            pass\n",
         refused('a chat that was not read here in the last twelve hours')),
        ('reading never expires', "        if self.now() - at > rules.limits['read_hours'] * 3600:\n", "        if not at:\n",
         refused('a chat that was not read here in the last twelve hours')),
        ('first messages not marked', "        if what in ('text', 'sticker', 'gif') and chat.kind == 'person' and m.first != (chat.top == 0):", "        if False:",
         refused('a first message that is not marked as one')),
        ('refused text accepted', "            if piece in out:\n", "            if False:\n", refused('a long dash')),
        ('invisible characters accepted', "        if out != view.clean(out):\n", "        if False:\n", refused('invisible characters in the text')),
        ('text not cleaned up', "        out = view.tidy(text)\n", "        out = text.strip()\n", AS_THEY_ARE),
        ('length counted wrong', "len(out.encode('utf-16-le')) // 2 > 4096", "len(out) > 4096", refused('characters that count twice toward the 4096')),
        ('unseen stickers accepted', "            if not self.store.has_looked(number):\n", "            if False:\n", refused('a sticker nobody has looked at')),
        ('unlabeled stickers accepted', "            if shows is None:\n", "            if False:\n", refused('a sticker without a label')),
        ('sticker label missing in the form', "            item.text = f'{self.account._emoji(item.document)} ({shows or item.ref})'.strip()\n", "            item.text = self.account._emoji(item.document)\n",
         AS_ASKED),
        ('other people\'s messages edited', "        if not m.out:\n", "        if False:\n", refused('editing somebody else\'s message')),
        ('old messages edited', "        if age > datetime.timedelta(hours=47):\n", "        if False:\n",
         'edits: not after 47 hours, and not for pictures'),
        ('pictures edited', " or view.media_kind(m) or not m.message:", ":", 'edits: not after 47 hours, and not for pictures'),
        ('missing message accepted', "            if found is None:\n                raise Refused(f'there is no message", "            if False:\n                raise Refused(f'there is no message",
         refused('a reply to a message that doesn\'t exist')),
        ('words accepted as reactions', "or any(c.isalnum() or c.isspace() for c in item.text)", "", refused('a reaction that is not an emoji')),
        ('only the first problem listed', "                wrong.append(f'message {n} (", "                wrong[:] = wrong or [''] and [f'x']\n                0 and wrong.append(f'message {n} (",
         'one bad message stops the whole batch, and all problems are listed at once'),
        ('bad messages dropped silently', "        if wrong:\n            raise Refused('\\n'.join(wrong))\n", "",
         'one bad message stops the whole batch, and all problems are listed at once'),
        ('no daily limit', "        if len(past) + len(new) > limits['day']:\n", "        if False:\n", 'limit: messages per day'),
        ('no limit for first messages', "        if firsts > limits['first_day']:\n", "        if False:\n", 'limit: first messages per day'),
        ('no limit for links', "        if links > limits['links_day']:\n", "        if False:\n", 'limit: messages with a link per day'),
        ('no limit for copies', "            elif len(set(chats)) > limits['same_text']:\n", "            elif False:\n",
         'limit: the same text to many chats'),
        ('no limit per batch', "        if len(messages) > rules.limits['batch']:\n", "        if False:\n", 'limit: messages in a batch'),
        ('same text twice to one chat', "            if chats.count(i.chat.id) > 1:\n", "            if False:\n",
         'limit: the same text twice to one chat within a day'),
        ('same batch sent again', "            if any(i.state in STARTED for i in r.items) and self.now() - r.made < 1800 \\\n", "            if False \\\n",
         'limit: the exact same batch again within half an hour'),
        ('held messages block a retry', "            if any(i.state in STARTED for i in r.items) and", "            if",
         'a held message can be sent after the chat was read again'),
        ('read marks count toward the limit', " and e.get('what') != 'read']", "]",
         'read marks and messages that were held back or failed don\'t count toward the daily limit'),
        ('full text missing in the form', "description=label if short != label else None", "description=None",
         'the owner sees every message with its exact text, all boxes checked, in one form for the whole batch'),
        ('boxes start unchecked', "(bool, Field(True, title=", "(bool, Field(False, title=",
         'the owner sees every message with its exact text, all boxes checked, in one form for the whole batch'),
        ('strangers not pointed out', "*(['you have never messaged them'] if new else [])", "*()", STRANGER),
        ('approval used twice', "        once, _ = self.shown.pop(key, (None, 0))\n", "        once, _ = self.shown.get(key, (None, 0))\n",
         'an approval works once: sending the same answer again shows a new form'),
        ('approval ignores the quote', "self.reply_to, self.about, self.seen, self.label()])", "self.reply_to, self.seen])", LAY_OPEN),
        ('changed messages not mentioned', "[i for i in items if i.box(once) not in boxes]", "[]", LAY_OPEN),
        ('approval ignores the sticker', " str(getattr(self.document, 'id', '')),", " '',", AS_SEEN),
        ('approval ignores what was read', " self.about, self.seen, self.label()])", " self.about, self.label()])", AS_SEEN),
        ('quoted message not checked again', "        if item.reply_to:\n", "        if False:\n", CHANGED),
        ('later reading replaces the approved state', "self.account.news(chat, item.seen[0], ours)", "self.account.news(chat, self.store.seen(chat.id)[0], ours)",
         'a chat that is read again while its answer is waiting: a message that came in after approval still holds it back'),
        ('approval never expires', "        if self.now() - r.made > STALE:\n", "        if False:\n",
         'approval lasts an hour: what has not been sent by then is held back'),
        ('marked as read despite skipped messages', " and seen and not skipped:\n", " and seen:\n", OLDER),
        ('form doesn\'t mention skipped messages', "        elif await self.account.skipped(chat, item.seen[1]):\n", "        elif False:\n", OLDER),
        ('other batches continue', "        self.stop(why)\n        return why\n", "        return why\n", LONG_PAUSE),
        ('running pause not noticed', "        if rest := self._rest():\n            return rest\n", "", LONG_PAUSE),
        ('sent despite a stop', "        if r.stopped:                                           # during a pause,", "        if False:                                               # during a pause,",
         'stopping during a pause Telegram asked for works right away, and the message is not sent'),
        ('stuck connection kept', "            self.account.broken = True\n", "", HUNG),
        ('sent but reported as failed', "        elif item.state != 'sent':\n", "        else:\n",
         'Telegram stops answering after a message was sent: it still counts as sent'),
        ('chat not checked again', "        chat = await self.account.again(chats.get(item.chat.id, item.chat))\n", "        chat = chats.get(item.chat.id, item.chat)\n",
         'a new rule or archiving the chat still counts after approval'),
        ('missing boxes count as checked', "answer.model_dump(exclude_unset=True)", "answer.model_dump()", 'a box the client leaves out counts as unchecked'),
        ('unchecked boxes ignored', "if checked.get(i.box(once)) is True]", "if i.box(once) in boxes]", 'messages the owner unchecks are not sent'),
        ('same names not told apart', " if new or twin else []", " if new else []", 'two people with the same name can be told apart in the form'),
        ('new messages ignored', "            if theirs and chat.kind == 'person':\n", "            if False:\n",
         'a message that came in after reading holds the answer back, and the chat stays unread'),
        ('owner\'s own messages ignored', "            if own:\n", "            if False:\n",
         'a message the owner wrote in the meantime holds the answer back'),
        ('rules checked only once', "        why = why_not(rules, chat) or await self._changed(r, item, chat)\n", "        why = await self._changed(r, item, chat)\n",
         ON_ITS_WAY),
        ('guard gets an empty list', "frozenset(c.id for c in chats.values() if why_not(rules, c))", "frozenset()", ON_ITS_WAY),
        ('formatting interpreted', "reply_to=item.reply_to, parse_mode=None)).id\n            elif item.what == 'edit':", "reply_to=item.reply_to, parse_mode='md')).id\n            elif item.what == 'edit':",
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
        ('reply_to dropped', "send_file(peer, item.document, reply_to=item.reply_to)", "send_file(peer, item.document)", AS_ASKED),
        ('unlabeled sticker not named', "({shows or item.ref})", "({shows})", UNLABELLED),
    ],
    'ghostwriter/app.py': [
        ('own messages count as read', "            if only_owner or LOCAL_CALL.get():\n", "            if LOCAL_CALL.get():\n",
         'only the newest messages count as read here: not an older page, and not a list of the owner\'s own'),
        ('older pages count as read', "            if before:\n                hub.store.saw_older(", "            if False:\n                hub.store.saw_older(",
         'only the newest messages count as read here: not an older page, and not a list of the owner\'s own'),
        ('notes can pass for our lines', "    return view.clean(text).strip().replace('\\n', '\\n    | ')\n", "    return view.clean(text).strip()\n", NOTES),
        ('notes on hidden chats shown', " and not rules.is_hidden(int(k), p['name'])]", "]", NOTES),
        ('long chat left out completely', "                if len(block) <= room or room < TEXT_MOST or len(found) < 2:\n", "                if True:\n",
         TOO_MUCH),
        ('size limit ignored', "            if len(block) > room:\n", "            if False:\n", TOO_MUCH),
        ('old messages count as news', "        told.update({} if told else {c.id: c.top for c in now.values()})\n", "", BETWEEN),
        ('news between calls lost', "        told.update({} if told else {c.id", "        told.update({c.id", BETWEEN),
        ('reading on the server counts', "            if only_owner or LOCAL_CALL.get():\n", "            if only_owner:\n", LOCAL_CALL),
        ('listing on the server counts', "        if not LOCAL_CALL.get():\n            hub.told", "        if True:\n            hub.told", LOCAL_CALL),
        ('waiting on the server uses up news', "        told = dict(hub.told) if LOCAL_CALL.get() else hub.told\n", "        told = hub.told\n", LOCAL_CALL),
        ('stickers viewed on the server count', "        if not LOCAL_CALL.get():\n            hub.store.looked", "        if True:\n            hub.store.looked",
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
        ('a minute per chat', "found, rules.tz, until)", "found, rules.tz, hub.account.clock() + HEAR_SECONDS)", NEWEST),
        ('declining counts as approval', "        if not isinstance(answer, AcceptedElicitation):\n", "        if False:\n",
         'declining, closing the form, or a broken answer: nothing is sent'),
        ('client without forms asked anyway', "        if able is None or (able.form is None and able.url is not None):\n", "        if False:\n",
         'a client that can\'t show the form: nothing is sent'),
        ('sent without asking', "        return Elicit(*hub.outbox.form(items, hub.outbox.key(messages)))\n", "        yes = hub.outbox.form(items, hub.outbox.key(messages))[1]\n        return AcceptedElicitation(data=yes(**{k: True for k in yes.model_fields}))\n",
         'the owner sees every message with its exact text, all boxes checked, in one form for the whole batch'),
        ('missing rules ignored', "        if rules is None:\n            raise ToolError(f'nothing is shown or sent", "        if False:\n            raise ToolError(f'nothing is shown or sent",
         'without a valid rules.json nothing is shown and nothing is sent'),
        ('Saved Messages read', "            if chat.kind == 'self':\n                raise ToolError('the owner\\'s Saved Messages can\\'t be read here')\n", "",
         HIDDEN),
        ('all stickers shown', "        found = [x for x in found if x[3] is not None and fits(x[1], x[3])]\n", "        found = [(r, e, d, s or '') for r, e, d, s in found if fits(e, s or '')]\n",
         'stickers and GIFs: only the ones that can be sent are listed, with their labels'),
        ('unlabeled ones not mentioned', "        note = f'{new} have no", "        note = '' and f'{new} have no",
         'stickers and GIFs: only the ones that can be sent are listed, with their labels'),
        ('any word matches', "            if wanted:\n                return all(", "            if wanted:\n                return any(",
         'stickers: search works across all packs, by word beginnings or emoji'),
        ('parts of words match', "any(h.startswith(w) for h in words(shows))", "any(w in h for h in words(shows))",
         'stickers: search works across all packs, by word beginnings or emoji'),
        ('emoji search broken', "            return not find or emoji", "            return True or emoji",
         'stickers: search works across all packs, by word beginnings or emoji'),
        ('empty cells count as looked at', "in zip(part, blobs) if blob)", "in zip(part, blobs))",
         'stickers: one that can\'t be drawn doesn\'t count as looked at, and a GIF without a cover is fetched whole'),
        ('GIF without a cover not fetched', "            if d.mime_type != 'application/x-tgsticker' and d.size <= WHOLE_MOST:\n", "            if False:\n",
         'stickers: one that can\'t be drawn doesn\'t count as looked at, and a GIF without a cover is fetched whole'),
        ('sending declared as reading', "@tool('Send messages', ToolAnnotations(read_only_hint=False, destructive_hint=True,", "@tool('Send messages', ToolAnnotations(read_only_hint=True, destructive_hint=False,",
         'the tools declare what they do: read, save a note, send'),
        ('labels asked for without need', "        new = 0 if rules.any_sticker else sum(", "        new = sum(", UNLABELLED),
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
        ('pauses not logged', "                print(f'telegram: asked for a pause of {record.args[1]} s', flush=True)\n", "                pass\n",
         PAUSE),
        ('values in the log', "        text = str(record.msg).split('\\n')[0][:150] if record.args else ''", "        text = record.getMessage()",
         'the library\'s own log messages are printed without the values in them'),
        ('stop signal ignored', "        asyncio.get_running_loop().add_signal_handler(sign, stop.set)\n", "        pass\n", HTTP),
        ('socket open to everybody', "    os.umask(0o077)\n", "    os.umask(0o022)\n", NEARBY),
    ],
    'ghostwriter/__main__.py': [
        ('a refusal crashes it', "    except urllib.error.HTTPError as e:\n        return False, json.load(e)\n", "", HTTP),
        ('end of input not passed on', "            door.shutdown(socket.SHUT_WR)\n", "", NEARBY),
        ('stop signal ignored', "    signal.signal(signal.SIGTERM, lambda *_: sys.exit())        # without it a container's first process ignores the stop signal\n", "",
         'the workers and the key updater stop when told to: a container\'s first process has to handle that itself'),
        ('large libraries always loaded', "from . import paths\n", "from . import login, paths\n", SMALL),
    ],
    'ghostwriter/extras.py': [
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
