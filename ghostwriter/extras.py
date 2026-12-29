"""Two commands for the owner on the server. Both work on a copy of the login (borrowed()) and go through the same guard as
the server itself, so they can read and nothing else.

  prove   does reading through the server leave a trace on the account? Prints numbers: no names, no ids, no text.
  table   Telegram's own number for every sticker in the owner's packs and every saved GIF, for labels.json.
"""
import asyncio
import datetime
import json
import sys
import urllib.request

from telethon import functions as f, types as t

from . import login, paths, speech
from .account import Account
from .rules import Rules


def through_the_server(tool, **args):
    """The text of the running server's answer."""
    body = json.dumps({'tool': tool, 'args': args}).encode()
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{paths.LOCAL_PORT}/call', data=body, timeout=100) as found:
            out = json.load(found)
    except OSError as e:
        sys.exit(f'the server does not answer ({e})')
    text = out.get('error') or ''.join(p.get('text', '') for p in out['content'])
    if out.get('isError') or 'error' in out:                    # no other error is shown, since it could quote a chat
        sys.exit(f'the server could not do it: {tool}' + f' ({text})' * text.startswith('Telegram is limiting'))
    return text


async def prove(pause=6):
    """Reads three unread chats with the server's own tool, uses every other way of reading once, and has the server transcribe a
    voice message and a video message the owner has not played yet (from the largest groups or channels that have one, never
    one a person sent them). Without the speech worker no voice message is ever fetched, so that part is skipped.
    Before and after, it asks Telegram itself for every chat's unread count and read mark, whether those two still count as
    not played, and for the account's own "last seen". Exits with 1 if any of it changed."""
    rules = Rules.load(f'{paths.CONFIG}/rules.json')

    def may(d, unread=True):
        who = d.id, d.name or '', getattr(d.entity, 'username', '') or ''
        return (d.unread_count or not unread) and not rules.is_never(*who) and not rules.is_hidden(*who)

    async def use(tool, **args):
        return await asyncio.to_thread(through_the_server, tool, **args)

    def person(d):
        return isinstance(d.entity, t.User) and not d.entity.bot and not d.entity.support

    async def state(tg):
        me = (await tg(f.users.GetUsersRequest([t.InputUserSelf()])))[0].status
        chats = {d.id: d async for d in tg.iter_dialogs(folder=0, ignore_migrated=True)}
        return f'{type(me).__name__.removeprefix("UserStatus")} {getattr(me, "was_online", "")}'.strip(), chats

    async def not_heard(tg, chats):
        """A voice message and a video message the owner has not played: {kind: (chat, number)}."""
        found, kinds = {}, 1 + speech.here()
        many = sorted((d for d in chats if may(d, unread=False) and not isinstance(d.entity, t.User)),
                      key=lambda d: -(getattr(d.entity, 'participants_count', 0) or 0))
        for d in many[:40]:
            async for m in tg.iter_messages(d.entity, limit=30, filter=t.InputMessagesFilterRoundVoice()):
                if m.media_unread and not m.out and not getattr(m.media, 'ttl_seconds', None) and (m.video_note or speech.here()):
                    found.setdefault('voice message' if m.voice else 'video message', (d, m.id))
            if len(found) == kinds:
                break
        return found

    if not login.which_login():
        sys.exit('Nobody has signed in yet.')
    async with login.borrowed('trace') as tg:
        seen, before = await state(tg)
        some = sorted((d for d in before.values() if may(d)), key=lambda d: d.unread_count)
        some = [d.id for d in ([d for d in some if person(d)][:2] + [d for d in some if d.is_group])[:3]]
        if not some:
            sys.exit('There is no unread chat to test with.')
        for i in some:
            text = await use('read_chats', chats=[i])
            print('read an unread chat through the server:', text.count('\n'), 'lines')
        day = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
        more = [('inbox', {'everything': True}), ('read_chats', {'chats': some, 'since': day}), ('left_on_read', {}),
                ('saved_files', {'days': 30}), ('search_messages', {'text': 'happy', 'since': day}), ('saved_gifs', {}),
                ('owner_notes', {})] + [('stickers', {'find': 'happy'})] * bool(await use('stickers'))
        for tool, args in more:
            print(f'used {tool}: {len(await use(tool, **args))} characters')
        link = await tg(f.messages.GetWebPagePreviewRequest('https://www.youtube.com/watch?v=jNQXAC9IVRw'))
        print('looked up the title of a link:', 'found' if getattr(getattr(link.media, 'webpage', None), 'title', '') else 'not there yet')
        new, heard = await not_heard(tg, before.values()), []
        if not speech.here():
            print('voice messages: skipped, because without the speech worker they are never fetched')
        for kind, (d, number) in new.items():
            text = await use('look', chat=d.id, messages=[number])
            print(f'a {kind} you have not played yet:', f'transcribed, {text.count(" ")} words' if '(transcript: "' in text
                  else 'fetched, but not transcribed')
        await asyncio.sleep(pause)
        seen_after, after = await state(tg)
        for kind, (d, number) in new.items():
            heard += [] if (await tg.get_messages(d.entity, ids=number)).media_unread else [kind]
    marks = [i for i, d in before.items() if i in after and after[i].dialog.read_inbox_max_id != d.dialog.read_inbox_max_id]
    fewer = [i for i in some if i in after and after[i].unread_count < before[i].unread_count]
    print('\nWhat Telegram says now:')
    print('unread before:', [before[i].unread_count for i in some], 'and after:', [after[i].unread_count for i in some if i in after])
    print('read marks that changed:', len(marks), 'of', len(before), 'chats')
    print('marked as played:', len(heard), 'of', len(new))
    print('last seen before:', seen, '| after:', seen_after)
    if marks or fewer or heard or seen != seen_after:
        sys.exit('\nSomething changed. If you used Telegram yourself just now, that was you: run it again.')
    print('\nNo trace.')


async def table():
    """{"packs": [{"short", "title", "stickers": [[number, emoji, kind, date], ...]}, ...], "gifs": [[number, kind, date], ...]}"""
    if not login.which_login():
        sys.exit('Nobody has signed in yet.')
    async with login.borrowed('table') as tg:
        packs = []
        for s in (await tg(f.messages.GetAllStickersRequest(hash=0))).sets:
            found = await tg(f.messages.GetStickerSetRequest(t.InputStickerSetID(s.id, s.access_hash), hash=0))
            packs.append({'short': s.short_name, 'title': s.title, 'stickers': [
                [str(d.id), Account._emoji(d), d.mime_type, f'{d.date:%Y-%m-%d}'] for d in found.documents]})
        gifs = [[str(d.id), d.mime_type, f'{d.date:%Y-%m-%d}'] for d in (await tg(f.messages.GetSavedGifsRequest(hash=0))).gifs]
    json.dump({'packs': packs, 'gifs': gifs}, sys.stdout)       # plain ASCII, so the console's code page doesn't matter
