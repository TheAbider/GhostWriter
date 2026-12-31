# Your Rules

GhostWriter reads three files from `config/`. You write them, and the server only reads them. Changes apply to the next call, no restart needed.

| File | What It's For |
|---|---|
| `rules.json` | Chats that never get a message, chats that stay hidden, and the limits. If it's missing or broken, nothing is shown or sent |
| `guide.md` | How you want things done, in your own words. The client is told to read it first. Optional |
| `labels.json` | What your stickers and GIFs show. Optional |

## rules.json

```json
{
  "never": [
    {"id": 123456789},
    {"name": "somebody"},
    {"name": "somebody who might show up later", "quiet": true}
  ],
  "hide": [{"name": "a chat that should never be shown"}],
  "refuse": ["\u2014"],
  "stickers": "all",
  "limits": {"day": 500, "links_day": 30},
  "timezone": "Europe/Berlin"
}
```

- **`never`** (the only required key, `[]` if there's nobody): chats that never get a message. They can still be read.
- **`hide`**: chats that aren't listed, read, searched, or found. This hides the chat itself, not what that person writes in a group. Telegram's own account, where login codes arrive, and your Saved Messages are always hidden.
- **`refuse`**: text that never belongs in your messages. The example is a long dash.
- **`stickers`**: `"all"`, or `"labeled"` for only the ones described in `labels.json`. `"labeled"` is the default.
- **`timezone`**: used for the times you see, the days you search by, and scheduled messages. The default is UTC, so set it before you schedule anything.
- **`about`**: a comment for yourself. Nothing reads it.

You can enter a person by id or by name. The id is safer, because names can change. `find_chat` shows it. A name matches the @username, the display name, or a whole word of either, ignoring case. If a `never` entry doesn't match any chat, you get a warning, because a typo protects nobody. `"quiet": true` turns that warning off.

An unknown key or a wrong type makes the whole file invalid. That's on purpose: a rule that is silently ignored is worse than no rule.

### Limits

| Key | Default | What It Limits |
|---|---|---|
| `batch` | 60 | Messages in one batch |
| `day` | 1000 | Messages in 24 hours. A scheduled one counts when you approve it and when it goes out |
| `first_day` | 10 | First messages to people you have no chat with yet, in 24 hours |
| `same_text` | 5 | Chats that get the same text (over 20 characters), in 24 hours |
| `links_day` | 10 | Messages with a link, in 24 hours |
| `read_hours` | 12 | After this many hours, a chat with new messages has to be read again before you can answer it |

`first_day`, `same_text`, and `links_day` are there because that's what spam looks like, and spam is what gets accounts limited.

## labels.json

```json
{"5372981976804366741": "a cat waves hello", "5372981976804366742": ""}
```

The key is Telegram's own number for a sticker or saved GIF. The text is what your client can search for, and what you see when you approve a message. An empty text means it's never sent, no matter what `stickers` says. To get the numbers:

```bash
docker compose exec -T server ghostwriter table > stickers.json
```

This lists every sticker in your packs with its emoji, and every saved GIF. The numbers stay the same when a pack changes. The positions don't.
