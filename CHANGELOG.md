# Changelog

Versions follow [semver](https://semver.org). Patch versions fix bugs, minor versions add features, and major versions need a change on your side.

## 1.3.0

New:

- When a message is held back because somebody wrote in the meantime, your client sees what came in. That counts as read here, but not on Telegram, so the text can be fixed and sent again right away.
- If somebody writes in a chat where a message is scheduled, `inbox` and `send_status` point it out. `read_chats` shows what is scheduled in a chat.
- `send_status` can show just one batch.
- There are finished images on GitHub, so you don't have to build them anymore. `git pull && docker compose up -d` updates. With `--build` it still builds them on your machine.

Changed:

- A chat that was read here days ago can be answered as long as nobody has written there since. If somebody has, the refusal says when it was last read.
- `send_status` lists each scheduled message once.

Fixed:

- If a message was refused after you had approved it, the answer no longer claims that you weren't asked.

## 1.2.0

New:

- `write_note` can save what you told somebody you'd do, with a date if there is one. `inbox` starts with those until they're done.
- If you leave somebody on read on purpose, you can say so. They stay off the lists until they write again.
- `read_chats` and the lists say whether a person has seen your last message.
- You can have one of your own messages deleted for everybody. It needs your approval in the form like everything else.
- `inbox` can list people you used to write with a lot but haven't in 30 days or more. You can also keep somebody off that list for good.
- After an update, `owner_notes` explains what's new for a month, so chats that were already open can use it too.

Changed:

- Messages from another year are shown with the year.

## 1.1.0

New:

- Photos, videos, and files can be sent. Put them into your Saved Messages and say who gets them. They go out as new messages with a caption, several as one album.
- You can change a text right in the form. Your version is sent, and the last changes are kept so the next drafts come closer to how you write.
- Messages can be scheduled, and taken back until they go out.
- Direct replies can quote part of a message, and a message can arrive without a sound.
- `left_on_read` lists people who wrote last and got no answer from you.
- `read_chats` and `search_messages` can be limited to certain days.
- `inbox` starts with the birthdays of today and tomorrow.
- Messages sent from here are marked `[drafted here]`, and `only_owner` leaves them out, so only what you typed counts as your style.
- A form you closed, or one your client never showed you, can be shown again for half an hour.
- `send_status` waits until everything is sent.
- YouTube links without a preview get their title.
- Notes can have 4,000 characters instead of 1,200.

Changed:

- A message that can't be sent is left out and named, and the others still go out. Before, it stopped the whole batch.
- Archived chats can get a message if you ask for exactly that one.

Fixed:

- Pinned chats counted as archived, so they couldn't be answered.
- Searching stickers took too long with many packs. The list and small pictures of them are kept on the server now.
- The workers sometimes took ten seconds to stop.

## 1.0.0

First public release.
