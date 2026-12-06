# Plugins

Every plugin is toggled and configured in the control panel. Changes apply immediately, even while
Discord is running. Markers like `-# 🗑️ deleted` use Discord's small-text markdown (`-#`).

## MessageLogger

- **Deletes:** a deleted message stays where it was, with a `-# 🗑️ deleted` line. This works for
  single and bulk deletes.
- **Edits:** previous versions appear under the message as `-# ✏️ was: …`.
- **Persistence:** deleted messages and edit history are saved in a local SQLite database and put
  back into channel history when it loads, even after a restart.
- **Attachments:** images and files you've viewed are cached locally (size limit configurable).
  When their message is deleted, the cached copy is served in place of the original.
- **Your own edits:** if you log your own messages, the marker lines are stripped from your edit
  before it's sent, so they never end up in the real message.

Limitation: only messages the proxy saw before they were deleted can be kept, meaning messages
received live or loaded while it was running.

| Option | Default |
|---|---|
| Ignore my own messages | off |
| Ignore bots | off |
| Log deletes / edits | on |
| Keep deleted attachments | on |
| Attachment cache size | 1024 MB |
| Ignored users / channels / servers | comma-separated IDs |
| Marker texts | `-# 🗑️ deleted`, `-# ✏️ was: ` |

## RelationshipNotifier

Desktop notifications for:

- a friend removing you
- an incoming friend request being cancelled
- being removed from a server (kick, ban or deletion; outages are ignored)
- being removed from a group DM

It doesn't notify about things you did yourself, such as leaving a server or removing a friend. On login
it compares against a snapshot and reports what changed while you were offline. Every
notification also shows up in the control panel's **Activity** tab.

## VcNarrator

Speaks events for the voice channel you're in: joins, leaves, your own moves, mutes and deafens.
The message templates support `{{USER}}` and `{{CHANNEL}}`.

| Engine | Linux | Windows | macOS |
|---|---|---|---|
| system | espeak-ng | SAPI (built-in voices) | `say` |
| piper | piper + paplay | n/a | n/a |

Options: volume, speed, voice, say own name or "you", strip non-latin characters, and the template
for each event.

## ClearURLs

Strips tracking parameters from links in messages you send and edit. Links inside inline code are
left alone. The rules cover generic tracking (`utm_*`, `fbclid`, `gclid`, `mc_eid`, …) plus
site-specific ones for YouTube, Spotify, X/Twitter, Instagram, TikTok, Reddit, Amazon, Facebook,
LinkedIn, Google and AliExpress.

## AnonymiseFileNames

Renames uploads, keeping the extension (and `SPOILER_`). The method is random (configurable
length), consistent (a fixed name) or timestamp. It handles both upload paths: the attachments
endpoint and multipart form uploads.

## NoTrack

Answers `/api/v*/science`, `/metrics` and `/track` (plus the error-reporting proxy) locally with
`204 No Content`, so they never reach Discord.

## SilentMessageToggle

Start a message with `@silent ` (configurable) to send it with Discord's
`SUPPRESS_NOTIFICATIONS` flag. **Always send silently** does that for every message.

## Translate

Off by default. Your text is sent to the provider you choose.

- **Outgoing:** `!tr:ja good morning` sends `おはよう`. `!tr hello` uses the default
  language. If translation fails, the message isn't sent and the client shows it as failed.
- **Incoming** (optional, can be limited to certain channels): foreign messages get a
  `-# 🌐 de: …` line a moment after they arrive.

| Provider | Cost | Notes |
|---|---|---|
| google | free, no key | The same endpoint Vencord uses |
| deepl | DeepL API Free key (500k chars/month) | Keys ending in `:fx` use the free endpoint |
| openai-compatible | depends | Ollama (local, free), Groq, OpenRouter, OpenAI, … Set base URL, model and key. |

## FriendsSince

Appends `-# 🤝 Friends since <date>` to a friend's profile bio.

## PauseInvitesForever

Off by default. When you pause invites on a server you manage, it also sets the server's
`INVITES_DISABLED` feature, so invites stay paused instead of expiring after 24 hours. Resuming
invites clears it.
