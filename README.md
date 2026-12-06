# phoenix-mods

Vencord-style plugins for **Discord Phoenix**, Discord's native Rust + GPUI desktop client.
Runs on Linux, Windows and macOS.

Phoenix has no JavaScript, webpack or React tree, so Vencord-style code injection has nothing to
hook into. phoenix-mods works one layer down: a local [mitmproxy](https://mitmproxy.org) addon sits between the client and
Discord and rewrites the API and gateway traffic. The client binary is never modified, so this
keeps working across client updates.

![Control panel](docs/img/control-panel.png)

## Plugins

| Plugin | What it does |
|---|---|
| **MessageLogger** | Deleted messages stay visible (`🗑️ deleted`). Edits show previous versions (`✏️ was: …`). Deleted images and files are served from a local cache. Everything persists across restarts. |
| **RelationshipNotifier** | Desktop notification when someone unfriends you, cancels a friend request, or you're removed from a server or group DM. Also catches removals that happened while you were offline. |
| **VcNarrator** | Speaks joins, leaves, moves, mutes and deafens in your voice channel (espeak-ng / Windows voices / macOS `say` / piper). |
| **ClearURLs** | Strips tracking parameters (`utm_*`, `fbclid`, `si`, …) from links you send. |
| **AnonymiseFileNames** | Random, consistent or timestamp names for files you upload. |
| **NoTrack** | Blocks Discord's analytics endpoints (`/science`, `/metrics`, `/track`). |
| **SilentMessageToggle** | `@silent ` prefix, or "always silent", sends without notifications. |
| **Translate** | `!tr:de hello` translates before sending. Optional translation line under incoming foreign messages. Google (free), DeepL Free, or any OpenAI-compatible API (Ollama, Groq, OpenRouter, …). |
| **FriendsSince** | Adds "Friends since <date>" to friends' profile bios. |
| **PauseInvitesForever** | Pausing invites on your server keeps them paused until you resume them. |

Details and options: [docs/plugins.md](docs/plugins.md).

Plugins that only change the UI (themes, extra buttons, PermissionsViewer, …) aren't possible
with this approach. Neither are FakeNitro and other paywall workarounds, and this project won't include those.

## Install

You need:

- **Discord Phoenix.** Get a build with [DiscordPhoenixPatcher](https://github.com/Vendicated/DiscordPhoenixPatcher).
- **Python 3.9+** and **PySide6** (control panel). The proxy addon runs on mitmproxy's own bundled Python.
- **mitmproxy** (the proxy). `uv tool install mitmproxy --with zstandard` is the easiest way.

| | Guide | Status |
|---|---|---|
| Linux | [docs/install-linux.md](docs/install-linux.md) | tested in daily use |
| Windows | [docs/install-windows.md](docs/install-windows.md) | tested (Windows 11 25H2): launch, proxy, MessageLogger |
| macOS | [docs/install-macos.md](docs/install-macos.md) | tested (Sequoia 15, x64): PAC proxy routing, MessageLogger |

Short version:

```sh
git clone https://github.com/moondotgz/phoenix-mods
cd phoenix-mods
python3 -m pip install --user PySide6   # or your distro's package
uv tool install mitmproxy --with zstandard
python3 gui.py --install                 # adds a menu entry, opens the control panel
```

In the control panel, open **Settings**, point it at your Phoenix folder, trust the certificate
(Windows/macOS only), then click **Launch Discord with mods**.

## Using with Sunbird

[Sunbird](https://github.com/sunbird-tools/sunbird) is an in-process Phoenix mod: it injects into
the client and can change the UI. It's a different approach that complements this one. Install
Sunbird, then turn on **Settings → Load Sunbird too**. Phoenix Mods then starts Discord through
Sunbird's launcher, with the proxy in front of it. You get both sets of plugins.

If both MessageLoggers are on, turn one off, or messages get marked twice. Plugins only phoenix-mods
has: VcNarrator, FriendsSince, PauseInvitesForever.

## How it works

```
Discord Phoenix ──HTTPS_PROXY──▶ mitmproxy on 127.0.0.1 ──▶ discord.com / gateway.discord.gg
                                   └─ main.py: plugins rewrite REST + gateway traffic
```

- The launcher starts mitmproxy and starts Phoenix with `HTTPS_PROXY` set. mitmproxy's
  certificate is trusted per-process on Linux (`SSL_CERT_FILE`). On Windows and macOS it has to
  be trusted in the user certificate store.
- The gateway websocket (zstd-stream JSON) is decompressed, run through the plugins, and
  recompressed with a separate compression stream for each connection.
- Only Discord hosts are intercepted. Everything else tunnels through untouched.

More: [how it works](docs/how-it-works.md) · [writing plugins](docs/writing-plugins.md) ·
[security & privacy](docs/security.md) · [troubleshooting](docs/troubleshooting.md)

## Disclaimer

Client modifications and traffic interception are against Discord's Terms of Service. Use at
your own risk. This project isn't affiliated with or endorsed by Discord. It includes no Discord
code or assets. You bring your own Phoenix build.

Inspired by [Vencord](https://github.com/Vendicated/Vencord). Builds come from
[DiscordPhoenixPatcher](https://github.com/Vendicated/DiscordPhoenixPatcher).

## License

[MIT](LICENSE)
