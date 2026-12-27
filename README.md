<p align="center">
  <img src=".github/assets/banner.png" alt="Telegram GhostWriter" width="100%">
</p>
<p align="center">
  <strong>Nothing gets marked as read until you're ready.</strong>
</p>
<p align="center">
  An MCP server for your own Telegram account. It reads in ghost mode, and it sends nothing you didn't approve.
</p>
<p align="center">
  <a href="#features">Features</a> &bull;
  <a href="#quick-start">Quick Start</a> &bull;
  <a href="#approving-messages">Approving Messages</a> &bull;
  <a href="#tools">Tools</a> &bull;
  <a href="#your-rules">Your Rules</a> &bull;
  <a href="#security">Security</a> &bull;
  <a href="CHANGELOG.md">Changelog</a>
</p>
<p align="center">
  <a href="https://github.com/TheAbider/GhostWriter/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/TheAbider/GhostWriter/actions/workflows/tests.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-6f42c1">
  <img alt="License MIT" src="https://img.shields.io/badge/license-MIT-green">
</p>

---

GhostWriter connects your own Telegram account to any [MCP](https://modelcontextprotocol.io) client. Ask who wrote, catch up on a dozen chats at once, search, look at photos, get voice messages as text, and answer a whole evening of messages in one go.

Normally, catching up means opening every chat, and everybody sees that you read their message. In ghost mode they don't.

It logs in as you, the same way Telegram Desktop does. It isn't a bot, and it isn't built for mass messaging.

```mermaid
---
config:
  look: classic
  theme: base
  htmlLabels: false
  flowchart: {wrappingWidth: 320, padding: 16, diagramPadding: 10, nodeSpacing: 34, rankSpacing: 46}
  themeVariables: {primaryColor: "#1b2733", primaryTextColor: "#e6edf3", primaryBorderColor: "#3fb68b", lineColor: "#7d8794", clusterBkg: "#8b949e1f", clusterBorder: "#8b949e80", titleColor: "#737d88", edgeLabelBackground: "#303a46"}
  themeCSS: ".node rect, .cluster rect {rx: 8px; ry: 8px} .edgeLabel rect, .edgeLabel .background {opacity: 1; fill: #303a46; rx: 5px} .edgeLabel text, .edgeLabel tspan {fill: #e6edf3; font-size: 14px} .cluster-label text, .cluster-label tspan {font-weight: 600}"
---
flowchart TB
  client["Your MCP client<br/>asks for your chats and shows you<br/>every message before it is sent"]
  tg["Telegram"]
  subgraph docker["Docker"]
    server["server<br/>has your login and your rules"]
    media["media<br/>opens photos and videos<br/>no network, no login"]
    speech["speech (optional)<br/>turns voice messages into text<br/>no network, no login"]
  end
  client <-->|"stdio, SSH,<br/>or HTTPS"| server
  tg <--> server
  server <--> media
  server <--> speech
```

## Features

**Ghost mode.** Reading never marks a chat as read, never moves your "last seen", and never marks a voice message as played. A chat is only marked as read when you answer it or say so. [One command](#testing-ghost-mode) shows you on your own account.

**You approve every message.** All messages come to you as one list with the exact texts. Uncheck anything you don't want to send. Without your OK nothing is sent, no matter what the client or a message in some chat says.

**Voice messages as text.** A speech model on your own machine transcribes them, in 25 European languages and without a GPU. Telegram can do that too, but then the sender sees that you played the message.

**Photos, videos, stickers, and GIFs.** Your client can look at all of them, and it can find your stickers and saved GIFs by word or emoji.

**Your own rules.** Chats that never get a message, chats that stay hidden, words you never use, and daily limits.

**Small attack surface.** About 3,200 lines of Python, with every package pinned by checksum. Only one container has your login. Files from strangers are opened in another one that has no network.

## Quick Start

You need Docker with Compose, and your own `api_id` and `api_hash` from <https://my.telegram.org> (under "API development tools"; any title works as long as it doesn't contain "Telegram").

### 1. Install

```bash
git clone https://github.com/TheAbider/GhostWriter && cd GhostWriter
cp -r config.example config
docker compose up -d --build
```

### 2. Log In

```bash
docker compose exec server ghostwriter login
```

It asks for those two values, your phone number (or shows a QR code), and the code Telegram sends you. Telegram will then tell you about a new login called "GhostWriter". That's this server. You can end it any time on your phone under Settings > Devices.

### 3. Connect Your Client

```json
{
  "mcpServers": {
    "ghostwriter": {"command": "docker", "args": ["exec", "-i", "ghostwriter", "ghostwriter", "stdio"]}
  }
}
```

If the server runs on another machine, put SSH in front of it or give it its own web address: [docs/remote.md](docs/remote.md).

> [!NOTE]
> Sending needs a client that can show you a form. MCP calls that [elicitation](https://modelcontextprotocol.io/specification/2025-06-18/client/elicitation). With any other client you can still read everything, but sending is refused.

On Linux with a strict umask the server may not be able to read `config`. If so, run `chmod -R a+rX config`.

## Approving Messages

Before anything is sent, you get a list like this:

```
Send these 3 messages from your Telegram account? Uncheck anything you don't want to send.

[x] Jake Smith (replying to "are we still on for friday?"): yes! 7 works
[x] Hiking group: sticker 😂 (a dog laughs)
[x] Pia (@pia_example, you have never messaged them): hi, Jake gave me your name
```

The server builds this list itself, from exactly what it would send. It also points out what's easy to miss: that you've never messaged somebody before, that two people have look-alike names, or that a chat has older unread messages you haven't been shown.

Whatever you approve is sent one message at a time, at a human pace. Right before each one, GhostWriter looks at the chat again. If the other person wrote in the meantime, or you did, that message is held back. Once an answer is sent, its chat is marked as read up to the last message you were shown. A message that gets interrupted while sending is never sent twice.

## Tools

| Tool | What It Does |
|---|---|
| `inbox` | Chats with unread messages, people first, muted and archived ones last |
| `read_chats` | Messages from up to 12 chats at once, with voice messages as text |
| `search_messages`, `find_chat` | Searches all chats for words, or finds a person or group by name |
| `look` | Photos, stickers, GIFs, videos (six frames and a transcript), and stories people replied to |
| `wait_for_news` | Waits until somebody writes or a group mentions you, then says who |
| `stickers`, `saved_gifs` | Finds your stickers and saved GIFs, with a picture of each |
| `owner_notes`, `write_note` | Your instructions and notes about people, stored on your server |
| `send_messages` | Sends a batch once you approve it: texts, stickers, GIFs, reactions, edits of your own messages, or just "mark as read" |
| `send_status`, `stop_sending` | Shows what was sent, and holds back everything that hasn't been yet |

No tool can delete, forward, join, leave, block, pay, or change settings. The server [refuses those requests](ghostwriter/guard.py) even if a bug asks for them.

## Your Rules

[`config/rules.json`](config.example/rules.json) decides which chats never get a message, which ones stay hidden, which words you never use, and how much can be sent in a day. Changes apply right away. If the file is missing or broken, nothing is shown or sent. [docs/rules.md](docs/rules.md) explains every key.

Some things are always refused, before you even see the list:

- a chat that hasn't been read here in the last 12 hours (you can change that number)
- archived chats, bots, and channels
- a name that doesn't match the chat
- invisible characters, and look-alike letters from another alphabet

## Voice Messages

This part is optional. Download the speech model once (660 MB):

```bash
docker compose run --rm get-model
```

Then put `COMPOSE_PROFILES=speech` in a file called `.env` next to `compose.yaml` and run `docker compose up -d --build` again. It uses up to 2 GB of memory while it works.

The model is NVIDIA's [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) in the [ONNX version by istupakov](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) (CC BY 4.0).

## Testing Ghost Mode

```bash
docker compose exec server ghostwriter prove
```

This reads three of your unread chats through the server and, if the speech worker is running, transcribes a voice message you haven't played yet. Then it asks Telegram for the unread counts and read marks of all your chats, for that voice message, and for your "last seen". It only prints numbers, never names or texts:

```
What Telegram says now:
unread before: [1, 2, 4] and after: [1, 2, 4]
read marks that changed: 0 of 87 chats
marked as played: 0 of 1
last seen before: Offline 2026-12-27 06:31:04+00:00 | after: Offline 2026-12-27 06:31:04+00:00

No trace.
```

## Security

- **The login is your whole account.** It's stored in the Docker volume `ghostwriter_private`. Anybody who can read that volume is signed in as you, and that includes everybody with root or Docker access on the machine. [docs/security.md](docs/security.md) explains what GhostWriter protects you from and what it can't.
- **Telegram has [terms for apps](https://core.telegram.org/api/terms).** They forbid tampering with read marks (1.4) and using what you read to build or run machine learning models (1.5). GhostWriter doesn't change any marks and doesn't keep copies of other people's messages. Whether your own use fits those terms is up to you.
- **Telegram limits accounts for spam.** That's what the limits in `rules.json` are for. Be careful when you raise them.

## Commands

```bash
docker compose exec server ghostwriter health                              # is it working?
docker compose exec server ghostwriter call send_status '{"hours": 48}'    # what was sent
docker compose exec server ghostwriter logout                              # end the login, at Telegram too
git pull && docker compose up -d --build                                   # update
```

`call` runs the reading tools and `stop_sending`, but it can't send. Check the [changelog](CHANGELOG.md) before you update.

## Tests

192 checks run the real Telegram library and a real MCP client against a fake Telegram that records every request. 282 mutation tests each break one line of the code and expect the right check to fail.

```bash
docker build -t ghostwriter-speech:test --target speech .
docker run --rm -v "$PWD:/w:ro" -w /w --entrypoint python ghostwriter-speech:test tests/checks.py
docker run --rm -v "$PWD:/w:ro" -w /w --entrypoint python ghostwriter-speech:test tests/breaks.py -j 8
```

## License

MIT. See [LICENSE](LICENSE). Not affiliated with Telegram. Built with [Telethon](https://codeberg.org/Lonami/Telethon) and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).
