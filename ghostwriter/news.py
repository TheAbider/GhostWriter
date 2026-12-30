"""What each version brought, newest first, for chats that were already open before an update. owner_notes shows it for a month
after the update, with the exact calls, and inbox points there for a week.

A client may keep using the list of tools it got when the chat began. So everything new is an argument of a tool that already
existed, and whoever knows about it can use it right away."""
NOTES_DAYS, INBOX_DAYS = 30, 7
NEWS = {
    '1.3.0': '''\
All of this also works in chats that were already open.
- send_messages takes an answer to a chat that was read here days ago, as long as nobody has written there since: no need to read it \
again. If it does refuse, it says when the chat was last read.
- When a message is held back because somebody wrote in the meantime, the answer shows what came in and counts it as read here (never on \
Telegram): change the text if needed and send it again right away.
- A scheduled message is marked in inbox and send_status once something was written in that chat since, and read_chats says at the top of \
a chat what is scheduled there. unschedule(batch="1231-180502", message=4) takes one back; then send another with the same send_at.
- send_status(batch="1231-180502") shows only that batch, without everything that is scheduled.''',
    '1.2.0': '''\
All of this also works in chats that were already open: pass these arguments even if your own list of tools doesn't show them yet.
- Promises: write_note(chat=ID, promise="send the pictures", due="2026-12-31") keeps what the owner told somebody they would do (due \
is optional). inbox starts with the open ones. write_note(promise_done=3) takes number 3 off the list.
- Done with a chat: write_note(chat=ID, done=true) when the owner leaves somebody on read on purpose. They stay off the lists until \
they write again. done=false undoes it.
- Seen or not: in a chat with one person, read_chats says whether they have seen the owner's last message, and so do the lists of \
chats. That helps to decide whether a nudge makes sense.
- Unsend: {"chat": ID, "to": "name", "unsend": 5005} in send_messages deletes one of the owner's own messages for everybody, after \
they approve it in the form like everything else.
- Gone quiet: inbox(which="gone_quiet") lists people the owner used to write with a lot, where nobody has written for 30 days; \
days=60 changes that. write_note(chat=ID, nudge=false) keeps a person off that list for good, nudge=true puts them back.
- inbox(which="left_on_read") is the same as left_on_read, for chats that don't have that tool.''',
}
