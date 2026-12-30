# Telegram GhostWriter

An MCP server for your own Telegram account. It reads your chats without marking anything as read, and it only sends messages you've approved.

It logs in as you, the same way Telegram Desktop does. It isn't a bot, and it's not meant for mass messaging.

- Reading doesn't mark a chat as read, doesn't change your "last seen", and doesn't mark voice messages as played. A chat is marked as read when you answer it or say so.
- Before anything is sent, you get a form with the exact texts. You uncheck what you don't want to send, and you can change a text right there.
- Messages can go out later, at a time you approved with them.
- Voice messages are turned into text on your own machine, in 25 European languages and without a GPU.
- Your client can look at photos, videos, stickers, and GIFs. It can send your own stickers, your saved GIFs, and photos or files you put into your Saved Messages.
- It keeps track of what you told people you'd do, who you left on read, and who you haven't talked to in a while.
- You can set chats that never get a message, chats that stay hidden, words you never use, and daily limits.

## Setup

You need Docker with Compose, and your own `api_id` and `api_hash` from <https://my.telegram.org> (under "API development tools"; any title works as long as it doesn't contain "Telegram").

1. Get it running:

   ```bash
   git clone https://github.com/TheAbider/GhostWriter && cd GhostWriter
   cp -r config.example config
   docker compose up -d
   ```

   This downloads the finished images from GitHub, for 64-bit PCs and ARM. If you'd rather build them yourself, add `--build`.

   On Linux with a strict umask the server may not be able to read `config`. If so, run `chmod -R a+rX config`.

2. Log in:

   ```bash
   docker compose exec server ghostwriter login
   ```

   It asks for those two values, your phone number (or shows a QR code), and the code Telegram sends you. Telegram will tell you about a new login called "GhostWriter", which is this server. You can end it on your phone under Settings > Devices.

3. Add it to your MCP client:

   ```json
   {
     "mcpServers": {
       "ghostwriter": {
         "command": "docker",
         "args": ["exec", "-i", "ghostwriter", "ghostwriter", "stdio"]
       }
     }
   }
   ```

   If the server runs on another machine, see [docs/remote.md](docs/remote.md).

Sending needs a client that can show you a form (MCP calls that [elicitation](https://modelcontextprotocol.io/specification/2025-06-18/client/elicitation)). With other clients you can read, but sending is refused.

## Approving messages

You get a form like this:

```
Send these 4 messages from your Telegram account? Uncheck anything you don't want to send.
You can change a text in the field below it.

Left out:
message 5 (Rowan): the owner never wants to message this chat

[x] Jake Smith (replying to "are we still on for friday?"): yes! 7 works
    Text for Jake Smith: yes! 7 works
[x] Hiking group: photo (the view from the ridge)
[x] [sends Thu 31 Dec 23:59] Mia Lopez: happy new year!!
    Text for Mia Lopez: happy new year!!
[x] Pia (@pia_example, you have never messaged them): hi, Jake gave me your name
    Text for Pia: hi, Jake gave me your name
```

The server writes this form from exactly what it would send. It also tells you if you've never messaged somebody before, if two people have look-alike names, or if a chat has older unread messages you haven't been shown. A message that can't be sent is left out and named, and the others still go out.

If you close the form by accident, or your client doesn't show it, you can have it shown again for half an hour.

The messages then go out one at a time. If the other person wrote something new in the meantime, or you did, that message is held back. Your client then sees what came in, so it can fix the text and ask you again. When an answer is sent, its chat is marked as read up to the last message you were shown.

Scheduled messages are handed to Telegram, so they go out even if the server is off by then. Until then you can take them back. If somebody writes in that chat before the message goes out, `inbox` and `send_status` point it out, because the text may not fit anymore.

Deleting one of your own messages works the same way. The box shows the text and says that it will be deleted for everybody.

## Tools

| Tool | What it does |
|---|---|
| `inbox` | Chats with unread messages, people first. Above them: what you told people you'd do, birthdays, and scheduled messages that may not fit anymore. It can also list people you used to write with a lot but haven't in 30 days or more |
| `read_chats` | Messages from up to 12 chats at once, or from certain days, with voice messages as text. It also says if a person has seen your last message, and what is scheduled there |
| `search_messages`, `find_chat` | Searches all chats for words, or finds a person or group by name |
| `look` | Photos, stickers, GIFs, videos (six frames and a transcript), and stories people replied to |
| `wait_for_news` | Waits until somebody writes or a group mentions you, then says who |
| `left_on_read` | People who wrote last and got no answer from you, not even a reaction. If that's on purpose, you can take them off the list until they write again |
| `saved_files` | The photos, videos, and files in your Saved Messages, so they can be sent. Nothing else in there is shown |
| `stickers`, `saved_gifs` | Finds your stickers and saved GIFs |
| `owner_notes`, `write_note` | Your instructions, notes about people, and what you promised them, stored on your server |
| `send_messages` | Sends what you approved, now or later: texts, direct replies, photos, files, stickers, GIFs, reactions, edits of your own messages, or just "mark as read". It can also delete one of your own messages for everybody |
| `show_form_again` | Shows a form again that you closed or never saw |
| `send_status`, `stop_sending` | Shows what was sent and what is scheduled, or stops what hasn't gone out yet |
| `unschedule` | Takes back a scheduled message |

It can only delete single messages that you wrote and approved for deletion, and its own scheduled ones. It can't delete chats, forward, join, leave, block, pay, or change settings. The server [refuses those requests](ghostwriter/guard.py) even if a bug asks for them.

## Rules

Your rules are in [`config/rules.json`](config.example/rules.json), and changes apply right away. If the file is missing or broken, nothing is shown or sent. [docs/rules.md](docs/rules.md) explains every key.

These are always refused:

- a chat that was never read here, or that has new messages and was last read more than 12 hours ago (you can change that number)
- bots and channels
- archived chats, unless you asked for exactly that one
- a name that doesn't match the chat
- invisible characters, and look-alike letters from another alphabet

## Voice messages

Optional. Download the speech model once (660 MB):

```bash
docker compose run --rm get-model
```

Then put `COMPOSE_PROFILES=speech` in a file called `.env` next to `compose.yaml` and run `docker compose up -d` again. It uses up to 2 GB of memory while it works.

The model is NVIDIA's [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) in the [ONNX version by istupakov](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) (CC BY 4.0). Telegram can transcribe too, but that marks the message as played.

## Checking that it leaves no marks

```bash
docker compose exec server ghostwriter prove
```

This reads three of your unread chats and uses every other way of reading once. If the speech worker is running, it also transcribes a voice message you haven't played yet. Then it asks Telegram what changed. It only prints numbers:

```
What Telegram says now:
unread before: [1, 2, 4] and after: [1, 2, 4]
read marks that changed: 0 of 87 chats
marked as played: 0 of 1
last seen before: Offline 2026-12-27 06:31:04+00:00 | after: Offline 2026-12-27 06:31:04+00:00

No trace.
```

## Security

- The login is your whole account. It's in the Docker volume `ghostwriter_private`, and anybody who can read that volume is signed in as you. That includes everybody with root or Docker access on the machine.
- There are three containers. Only `server` has your login and talks to Telegram. The other two open files from strangers and transcribe voice messages, and they have no network.
- [Telegram's terms for apps](https://core.telegram.org/api/terms) forbid tampering with read marks (1.4) and using what you read to build or run machine learning models (1.5). GhostWriter doesn't change any marks and doesn't keep copies of other people's messages. Whether your own use fits those terms is up to you.
- Telegram limits accounts for spam. Be careful when you raise the limits in `rules.json`.

[docs/security.md](docs/security.md) has the rest.

## Commands

```bash
docker compose exec server ghostwriter health                              # is it working?
docker compose exec server ghostwriter call send_status '{"hours": 48}'    # what was sent
docker compose exec server ghostwriter logout                              # sign out at Telegram too
git pull && docker compose up -d                                           # update
```

`call` runs the reading tools and `stop_sending`, but it can't send. Check the [changelog](CHANGELOG.md) before you update.

## Tests

They run against a fake Telegram, so you don't need an account:

```bash
docker build -t ghostwriter-speech:test --target speech .
docker run --rm -v "$PWD:/w:ro" -w /w --entrypoint python ghostwriter-speech:test tests/checks.py
docker run --rm -v "$PWD:/w:ro" -w /w --entrypoint python ghostwriter-speech:test tests/breaks.py -j 8
```

The second one breaks the code on purpose, one line at a time, and expects the first one to notice.

MIT license. Not affiliated with Telegram. Built with [Telethon](https://codeberg.org/Lonami/Telethon) and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).
