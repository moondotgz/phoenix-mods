# Writing a plugin

A plugin is a class in `mods/` that subclasses `mods.common.Plugin`, plus an entry in
`mods/config.py`'s `SCHEMA` (for its toggle and options in the GUI).

## 1. Schema

```python
# mods/config.py, in SCHEMA
{
    "id": "shout", "name": "Shout", "default": False,
    "desc": "Upper-cases messages that start with !shout.",
    "options": [
        opt("prefix", "!shout ", "Prefix"),
    ],
},
```

Option kinds are inferred from the default (`bool`, `int`, `float`, `str`), or set explicitly:
`"choice"` (with `choices`), `"secret"` (masked), `"path"` (file picker).

## 2. Code

```python
# mods/shout.py
from .common import Plugin

class Shout(Plugin):
    id = "shout"

    def outgoing_message(self, msg, flow):
        prefix = self.opts["prefix"]
        if msg.content and msg.content.startswith(prefix):
            msg.content = msg.content[len(prefix):].upper()
```

Register it in `main.py`'s `PLUGINS` list. Order matters for outgoing messages.

## Hooks

| Hook | When |
|---|---|
| `events = {...}` + `on_dispatch(p)` | Gateway dispatches of these types. Return `None` (unchanged) or a list of payloads to send instead. |
| `outgoing_message(msg, flow)` | You send (`POST`) or edit (`PATCH`) a message. `msg.content`, `msg.data`, `msg.file_parts()`, `msg.rename_file_part()`. |
| `async outgoing_message_async(msg, flow)` | Same, for work that waits on the network. Set `flow.response` to refuse the send. |
| `request(flow)` | Any intercepted request. Set `flow.response` to answer locally. |
| `response(flow)` | Any intercepted response. |
| `decorations()` | Line prefixes you add to message content. They're stripped from the user's own edits. |

## Useful bits

- `self.opts`: this plugin's current options (live-reloaded).
- `self.state`: `self_id`, `users`, `guilds`, `channels`, `relationships`, `name_of(uid)`,
  `channel_name(cid)`.
- `self.state.inject({"t": "MESSAGE_UPDATE", "d": {...}})`: send an extra dispatch to the client
  at any time (e.g. from an asyncio task).
- `mods.common.notify(title, body)`: native notification plus an Activity-tab entry.
- Blocking I/O: run it with `asyncio.get_running_loop().run_in_executor(...)`, never inline in a
  gateway hook.
- Never log message content, request bodies or headers. Gateway client payloads include your token.

## Testing

Hooks are plain functions, so they're easy to drive with `mitmproxy.test.tflow`. Set the
`XDG_*_HOME` variables to a temp directory first, so tests don't touch your real data.
