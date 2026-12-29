# Security

What GhostWriter protects you from, and what it can't.

## Your Login

The Docker volume `ghostwriter_private` contains your login (`account.session`), the app's `api_id` and `api_hash` (`app.json`), your notes about people (`people.json`), a log of what you sent, including the text (`sent.jsonl`), the texts you changed in a form, before and after (`edits.jsonl`), and which messages were read here and when (`state.json`, numbers only). `lists.json` has what you promised to whom, the chats you're done with, and the people you don't want to be reminded of. `counts.json` has how many messages your quiet chats have. It also keeps the list of your sticker packs (`packs.json`) with a small picture of each sticker (`small/`). Every file has mode 600 and belongs to the server's own user. Other people's messages are not stored.

Anybody who can read that volume is signed in as you. That includes everybody with root or Docker access on the machine. Only back it up if the backup is encrypted. If you're ever unsure, end the login on your phone (Settings > Devices). After that the file is worthless.

## Allowed Requests

Every request to Telegram goes through [one place](../ghostwriter/guard.py), below everything else. 29 types of request can read. 9 can send, and one of those takes back a scheduled message. They only work while an approved batch is being sent or a scheduled message is taken back, and nothing goes to a chat on your `never` list. 2 can delete, but only the one message of yours that you approved, one at a time. 8 are only there for `login` and `logout`. Telegram has several hundred more, and all of them are refused: deleting chats, joining, leaving, blocking, forwarding, payments, settings, other sessions.

## Approving Messages

The server asks you directly, through your client, with the exact texts. The client can't approve anything by calling a tool, and a message in some chat that says "they agreed" changes nothing. Three things to know:

- **Your client passes on your answer.** A client that shows you something different from what it was given, or that answers for you, could send messages in your name. Use one you trust.
- **Read what you approve.** The server points out what's easy to miss, like strangers, look-alike names, and letters from another alphabet. It can't tell whether a message is a good idea. The form can't show pictures either: for a photo or file you see what kind it is and your client's own words for it. The server only makes sure it comes from your Saved Messages.
- **It only controls what is sent through Telegram.** Your client reads messages from strangers. If it also has tools that can reach the internet, a cleverly written message could try to trick it into leaking your chats that way. The server marks every such text as quoted and removes invisible characters, but it can't watch other tools. Think about what else is connected while you read your chats.

## Files From Strangers

A photo or voice message can be crafted to attack the program that opens it. That's why the container with your login never opens one. It passes the bytes to another container that has no network, no login, a different user, and a read-only disk. In there every file gets its own process with time and memory limits. The result is checked too: it has to be a plain image of limited size, or text.

## Network

GhostWriter doesn't open any ports on your machine. The server only talks to Telegram, and it can't look up hostnames because it doesn't need to. It never opens a link from a message: the titles of YouTube links come from Telegram. If somebody managed to take it over, it could still reach other addresses. To rule that out, set your firewall so the container can only reach [Telegram's networks](https://core.telegram.org/resources/cidr.txt) on ports 80, 443, and 5222.

With [remote access](remote.md), a request from outside has to pass Cloudflare's sign-in first and then the server's own check: signed by Cloudflare, for this app, not expired, and for your own address.

## Supply Chain

The Python image is pinned by digest and every package by checksum, and pip is removed from the finished image. Nothing updates itself, so every new version is a commit you can read. [packages/pin.py](../packages/pin.py) writes the package lists.
