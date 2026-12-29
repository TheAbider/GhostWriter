"""Messages as plain lines of text. What other people wrote is always quoted so it can't pass for one of our own lines: further
lines of a message start with "    | ", a name that could be mistaken for something else is put in quotes, and invisible
characters are removed. Hidden in a stranger's message they could talk to the reader behind the owner's back; hidden in an
approved message they could carry something out that the owner never saw."""
import datetime
import functools
import re
import unicodedata

from telethon import types as t, utils

# characters that show nothing, or just a gap, although Unicode lists them as letters, marks, or symbols
FILLERS = frozenset('\u034f\u115f\u1160\u17b4\u17b5\u180b\u180c\u180d\u180f\u2800\u3164\uffa0\ufffc\U0001d159\U00016fe4'
                    + ''.join(map(chr, (*range(0xfe00, 0xfe10), *range(0xe0100, 0xe01f0)))))
EMOJI = ('\u00a9\u00ae\u203c\u2049\u2122\u2139\u2190-\u21ff\u2300-\u23ff\u2460-\u24ff\u25a0-\u27bf\u2900-\u297f\u2b00-\u2bff'
         '\u3030\u303d\u3297\u3299\U0001f000-\U0001faff')
# where such a character is part of a visible emoji: its color form, a keycap, the joiner of a combined one, three flags
GLUE = (f'(?<=[{EMOJI}])\ufe0f|(?<=[0-9#*])\ufe0f(?=\u20e3)|(?<=[{EMOJI}\ufe0f])\u200d(?=[{EMOJI}])'
        '|(?<=\U0001f3f4)\U000e0067\U000e0062(?:\U000e0065\U000e006e\U000e0067|\U000e0073\U000e0063\U000e0074'
        '|\U000e0077\U000e006c\U000e0073)\U000e007f')
PLAIN = str.maketrans({'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"', '\u2013': '-', '\u2014': '-'})
YOUTUBE = re.compile(r'(?i)(?:youtube\.com/(?:watch\?(?:[^\s#]*&)?v=|shorts/|live/|embed/)|youtu\.be/)([\w-]{11})(?![\w-])')
# for each Latin letter the ones that look like it: Cyrillic, Greek, Armenian, Cherokee, Lisu, phonetic
ALIKE = {chr(int(number, 16)): letter for letter, numbers in {
    'a': '430 410 3b1 391 251 13aa a4ee', 'b': '412 42c 392 13f4 a4d0', 'c': '441 421 3f2 3f9 13df a4da', 'd': '501 13a0 a4d3',
    'e': '435 415 395 13ac a4f0', 'f': 'a4dd', 'g': '261 581 13c0 a4d6', 'h': '4bb 41d 397 570 13bb a4e7',
    'i': '456 406 3b9 399 131 13a5 a4f2', 'j': '458 408 237 13ab a4d9', 'k': '43a 41a 3ba 39a 13e6 a4d7',
    'l': '4cf 4c0 1c0 53c 13de a4e1', 'm': '41c 39c 13b7 a4df', 'n': '39d 578 a4e0', 'o': '43e 41e 3bf 39f 585 555 a4f3',
    'p': '440 420 3c1 3a1 13e2 a4d1', 'q': '51b 51a 566', 'r': '13a1 13d2 a4e3', 's': '455 405 54f 13da 13d5 a4e2',
    't': '422 3a4 13a2 a4d4', 'u': '57d 54d 3c5 a4f4', 'v': '3bd 474 475 13d9 a4e6', 'w': '51d 51c 13b3 13d4 a4ea',
    'x': '445 425 3a7 a4eb', 'y': '443 423 4ae 4af 3a5 3b3 a4ec', 'z': '396 13c3 a4dc'}.items() for number in numbers.split()}


@functools.lru_cache(None)
def unseen(c):
    """Whether this character is invisible or not what it seems: controls, marks that reverse text, fillers, odd spaces."""
    kind = unicodedata.category(c)
    return c not in ' \n' and (kind in ('Cc', 'Cf', 'Cs', 'Co', 'Zs', 'Zl', 'Zp') or c in FILLERS
                               or kind == 'Cn' and not '\U0001f000' <= c <= '\U0001faff')   # an emoji newer than this Python


def clean(text):
    """The text without invisible characters. Tabs and odd spaces become plain spaces."""
    text = text or ''
    odd = ''.join(c for c in set(text) if unseen(c))
    if not odd:
        return text
    return re.sub(f'({GLUE})|[{re.escape(odd)}]',
                  lambda m: m[1] or (' ' if m[0] == '\t' or unicodedata.category(m[0])[0] == 'Z' else ''), text)


def tidy(text):
    """No trailing spaces, no double spaces, no two empty lines in a row: nothing is left that could hide a code."""
    return re.sub(r'\n{3,}', '\n\n', re.sub(r' +\n', '\n', re.sub(' {2,}', ' ', text))).strip()


def length(text):
    """The length in characters as Telegram counts them: an emoji is two."""
    return len(text.encode('utf-16-le')) // 2


def typed(text):
    """A text from a field of the form, with the curly quotes and long dashes a phone's keyboard makes turned back into plain
    ones."""
    return tidy(re.sub(r'\n +', '\n', clean(text).translate(PLAIN)))


def disguised(text):
    """The first word with look-alike letters, or ''. In a text with Latin letters, each of them could carry something the eye
    doesn't see. A real word in another language is fine, because it has letters of its own too."""
    def odd(c):
        return c in ALIKE or not c.isascii() and c not in '\u00aa\u00ba' and unicodedata.normalize('NFKC', c).isascii()
    if re.search('[A-Za-z]', text):
        for word in ''.join(c if c.isalpha() else ' ' for c in text).split():
            if any(map(odd, word)) and all(odd(c) or unicodedata.name(c, '').startswith('LATIN') for c in word):
                return word
    return ''


@functools.lru_cache(8192)
def skeleton(name):
    """A name as the eye sees it: without accents, emoji, punctuation, and case, and every look-alike as the letter it imitates."""
    def plain(c):
        words = unicodedata.name(c, '').split()
        return ALIKE.get(c) or next((w for w in words if len(w) == 1 and words[0] == 'LATIN'), c)
    flat = ''.join(map(plain, unicodedata.normalize('NFKD', clean(name)))).casefold()
    return ''.join(c for c in flat if c.isalnum()).replace('i', 'l').replace('1', 'l').replace('0', 'o')


def alike(one, two):
    return one.casefold() == two.casefold() or skeleton(one) != '' and skeleton(one) == skeleton(two)


def one_line(text, most=80):
    text = ' '.join(clean(text).split())
    return text if len(text) <= most else text[:most - 3].rstrip() + '...'


def name_of(entity):
    if entity is None:
        return 'somebody'
    if isinstance(entity, t.User) and entity.deleted:
        return 'Deleted Account'
    return one_line(utils.get_display_name(entity), 48).replace('"', "'") or 'no name'


def named(name):
    """A name in one of our lines: in quotes if it could be mistaken for more than a name (a colon ends it there), or for "me"."""
    return f'"{name}"' if any(c in name for c in ':|[') or skeleton(name) == 'me' else name


def quoted(m, most=160):
    """A message in one line, for whatever replies to it. If it is cut, it says how much is missing."""
    text = one_line(m.message, 9999) or describe(m) or 'a message'
    return text if len(text) <= most else f'{text[:most].rstrip()}... [{len(text) - most} more characters]'


def mark(m):
    """What a message says and shows, to tell later whether it was changed. (Link previews don't count: they show up later.)"""
    kind = media_kind(m)
    return f'{kind} {getattr(m.photo or m.document, "id", 0) if kind else 0} {m.message}'


def videos(m):
    """The ids of the YouTube videos a message links to, except the one whose title its own preview shows."""
    links = [e.url for e in m.entities or [] if isinstance(e, t.MessageEntityTextUrl)]
    found, own = dict.fromkeys(YOUTUBE.findall(' '.join([m.message or '', *links]))), m.web_preview
    return [v for v in found if not (own and own.title and v in YOUTUBE.findall(own.url))]


def when(date, tz, now):
    """A moment in the owner's timezone, with its year if that isn't this one."""
    at = date.astimezone(tz)
    return f'{at:%a %d %b}{f" {at:%Y}" * (at.year != datetime.datetime.fromtimestamp(now, tz).year)} {at:%H:%M}'


def clock(seconds):
    seconds = int(seconds or 0)
    return f'{seconds // 60}:{seconds % 60:02d}'


def size(n):
    return f'{n / 1e6:.1f} MB' if n >= 1e6 else f'{max(1, round(n / 1e3))} KB'


def media_kind(m):
    """photo, sticker, gif, round (a video message), video, voice, audio, image (a picture sent as a file), file, or ''."""
    if getattr(m, 'photo', None) and not m.web_preview:
        return 'photo'
    if m.web_preview or not getattr(m, 'document', None):
        return ''
    if m.sticker:
        return 'sticker'
    if m.gif:
        return 'gif'
    if m.video_note:
        return 'round'
    if m.video:
        return 'video'
    if m.voice:
        return 'voice'
    if m.audio:
        return 'audio'
    return 'image' if (m.file.mime_type or '').startswith('image/') else 'file'


def once(m):
    """A photo or video that can only be viewed once: never opened here."""
    return bool(getattr(m.media, 'ttl_seconds', None))


def describe(m):
    """What a message contains besides its text, in brackets."""
    if once(m):
        return '[a photo or video that can only be viewed once: only the owner can open it]'
    kind = media_kind(m)
    if kind == 'photo':
        return '[photo]'
    if kind == 'sticker':
        return f'[sticker {one_line(m.file.emoji or "", 8)}]'.replace(' ]', ']')
    if kind == 'gif':
        return '[GIF]'
    if kind in ('round', 'video', 'voice'):
        return f'[{ {"round": "video message", "voice": "voice message"}.get(kind, kind) } {clock(m.file.duration)}]'
    if kind == 'audio':
        return f'[audio {one_line(m.file.title or m.file.name or "", 60)} {clock(m.file.duration)}]'
    if kind in ('image', 'file'):
        return f'[{ {"image": "image file"}.get(kind, kind) } {one_line(m.file.name or "", 60)} {size(m.file.size or 0)}]'
    media = m.media
    if m.web_preview:
        return f'[link preview: {one_line(m.web_preview.title or m.web_preview.site_name or "", 80)}]'
    if isinstance(media, t.MessageMediaPoll):
        question, answers = media.poll.question, media.poll.answers
        texts = [getattr(x, 'text', x) for x in (question, *(a.text for a in answers))]
        return f'[poll: {one_line(texts[0], 120)} ({" / ".join(one_line(x, 40) for x in texts[1:])})]'
    if isinstance(media, t.MessageMediaContact):
        return f'[contact: {one_line(f"{media.first_name} {media.last_name}", 60)}]'
    if isinstance(media, t.MessageMediaVenue):
        return f'[place: {one_line(media.title, 80)}]'
    if isinstance(media, (t.MessageMediaGeo, t.MessageMediaGeoLive)):
        return '[location]'
    if isinstance(media, t.MessageMediaDice):
        return f'[{media.emoticon} {media.value}]'
    if isinstance(media, t.MessageMediaStory):
        return '[story]'
    if media is None or isinstance(media, (t.MessageMediaEmpty, t.MessageMediaWebPage)):
        return ''
    return f'[{type(media).__name__.removeprefix("MessageMedia").lower()}]'


def reactions(m):
    found = getattr(m, 'reactions', None)
    out = []
    for r in getattr(found, 'results', None) or []:
        sign = getattr(r.reaction, 'emoticon', None) or 'custom'
        out.append(f'{one_line(sign, 8)}{r.count if r.count > 1 else ""}' + (' (mine)' if r.chosen_order is not None else ''))
    return f'[reactions: {" ".join(out)}]' if out else ''


def service(m):
    """A line for what Telegram itself reports in a chat (somebody joined, a call, a pinned message)."""
    kind = type(m.action).__name__.removeprefix('MessageAction')
    return '[' + re.sub(r'(?<!^)(?=[A-Z])', ' ', kind).lower() + ']'


def author(m, me):
    """Who wrote it; "me" is only ever the owner."""
    return 'me' if m.out or m.sender_id == me else named(name_of(m.sender))


def story_of(m):
    """(whose, number) of the story a message replies to or shares, or None."""
    if isinstance(m.reply_to, t.MessageReplyStoryHeader):
        return m.reply_to.peer, m.reply_to.story_id
    if isinstance(m.media, t.MessageMediaStory):
        return m.media.peer, m.media.id
    return None


def unheard(m):
    """A voice or video message that has not been played yet: by the owner, or by the others if the owner sent it."""
    return bool(m.media_unread) and media_kind(m) in ('voice', 'round')


def story(item, whose, tz):
    """A story in a few words, for the messages about it. None means it is gone, False that it was not opened."""
    if item is False:
        return f'{whose} story, not opened here'
    if not isinstance(item, t.StoryItem):
        return f'{whose} story, no longer available'
    media = item.media
    kind = 'photo' if isinstance(media, t.MessageMediaPhoto) else 'video' if isinstance(media, t.MessageMediaDocument) else 'picture'
    said = one_line(item.caption, 200)
    return f'{whose} story from {item.date.astimezone(tz):%a %d %b %H:%M}: {kind}' + (f', "{said}"' if said else '')


def message(m, tz, now, me, replied=None, story='', heard='', drafted=False, titles=()):
    """One message: "#551 Fri 26 Dec 21:03 Jake: text [photo]", with further lines of its text indented."""
    parts = ['[drafted here]'] if drafted else []
    if m.action is not None:
        parts.append(service(m))
    if m.fwd_from:
        source = m.forward.sender or m.forward.chat if m.forward else None
        parts.append(f'[forwarded from {named(name_of(source) if source else one_line(m.fwd_from.from_name or "somebody", 48))}]')
    if replied is not None:
        parts.append(f'[reply to #{replied.id} {author(replied, me)}: "{quoted(replied, 60)}"]')
    elif m.reply_to_msg_id:
        parts.append(f'[reply to #{m.reply_to_msg_id}]')
    if story:
        parts.append(f'[{"reply to" if m.media is None or not isinstance(m.media, t.MessageMediaStory) else "shares"} {story}]')
    text = clean(m.message).strip()
    if text:
        parts.append(text.replace('\n', '\n    | '))
    if m.action is None and not (story and isinstance(m.media, t.MessageMediaStory)):
        parts.append(describe(m))
    parts += [f'[YouTube: {x}]' for x in titles]
    if heard:
        parts.append(f'[transcript: "{one_line(heard, 4000)}"]')
    if unheard(m):
        parts.append('[not played yet]')
    if m.edit_date and not m.edit_hide:
        parts.append('[edited]')
    parts.append(reactions(m))
    return f'#{m.id} {when(m.date, tz, now) if m.date else "?"} {author(m, me)}: ' + ' '.join(p for p in parts if p)


def preview(m, me):
    if m is None:
        return ''
    text = service(m) if m.action is not None else one_line(m.message, 70) or describe(m)
    return ('me: ' if m.out else '') + text
