# How it works

## Why a proxy

Discord Phoenix is one native Rust binary. Its UI is built with GPUI, and an embedded CEF only
handles a few web views (payments, activities). There is no JavaScript to patch. The release
build also has its developer endpoint overrides (`LIBDISCORD_API_BASE`, …) compiled out. It does
honor the standard `HTTPS_PROXY` variable, and it validates TLS against the OS trust store, which
`SSL_CERT_FILE` overrides on Linux.

So phoenix-mods runs [mitmproxy](https://mitmproxy.org) on `127.0.0.1` with one addon
(`main.py`), and launches Phoenix pointed at it.

```
┌──────────────┐  HTTPS_PROXY   ┌───────────────────────────┐        ┌───────────────────┐
│ Phoenix      │ ─────────────▶ │ mitmdump + main.py        │ ─────▶ │ discord.com       │
│ (unmodified) │ ◀───────────── │  ├ gateway codec          │ ◀───── │ gateway.discord.gg│
└──────────────┘                │  ├ plugins (mods/*.py)    │        │ cdn / media       │
                                │  └ state (users, guilds…) │        └───────────────────┘
                                └───────────────────────────┘
```

Only `discord.com`, `*.discord.gg`, `discordapp.com` and `discordapp.net` are intercepted
(`allow_hosts`). Spotify, Google and everything else are passed through as plain tunnels.

## Gateway

Phoenix connects with `?encoding=json&v=9&compress=zstd-stream`. Every server message is one
chunk of a single zstd stream that lasts as long as the connection.

1. `GatewayCodec` keeps a zstd (or zlib) decompressor for the server's stream and a separate
   compressor for the client's.
2. Each payload is decompressed. A cheap regex peeks at its `"t"`. Only event types some
   enabled plugin cares about get parsed.
3. Plugins can pass a payload through, rewrite it, or turn it into several (e.g. a
   `MESSAGE_DELETE_BULK` becomes several `MESSAGE_UPDATE`s plus a smaller bulk delete).
4. The output is recompressed with our compressor and sent to the client.

### Ordering

Because the client decodes one continuous stream, our compressor's output must reach it in
exactly the order it was produced. Extra payloads are injected with mitmproxy's
`inject.websocket` as **raw JSON**. Injected messages pass through the same
`websocket_message` hook right before they're sent, and that's where they get compressed. So
compression order always matches send order, including for payloads plugins inject later
(e.g. Translate adding a translation after the API call returns).

## REST

- `request` hooks can answer locally (NoTrack, cached attachments) or rewrite outgoing bodies.
  Messages are sent as JSON or as multipart with `payload_json`. `MessageBody` handles both,
  including file-part names.
- `response` hooks rewrite results: message history pages (MessageLogger re-inserts deleted
  messages and edit history) and profiles (FriendsSince).

## Shared state

`State` is built from `READY`, `GUILD_*`, `CHANNEL_*`, `RELATIONSHIP_*` and message authors. It
holds your user ID, user names, guild and channel names, relationships and the live gateway flow
(for injection).

## Launching

`launcher.py` checks the setup, starts mitmdump and (on Windows/macOS) the PAC server. It then starts Phoenix with `HTTPS_PROXY`
set, plus `SSL_CERT_FILE` on Linux. It keeps the proxy alive while any Phoenix process
exists, since the updater may restart the app. On macOS, it re-signs the patched `.app` ad hoc
first.

## Proxy routing per OS

| OS | How Phoenix picks a proxy | What phoenix-mods does |
|---|---|---|
| Linux | `HTTPS_PROXY` | sets it for the Discord process |
| Windows | `HTTPS_PROXY` and/or Windows proxy settings | both: env var, plus a per-user PAC (`AutoConfigURL`) while running |
| macOS | system proxy settings only (`SCDynamicStore`) | one-time: network services point at a PAC URL that only exists while running |

The PAC (`mods/system.py: pac_text`) returns `PROXY 127.0.0.1:<port>; DIRECT` for `discord.com`,
`discord.gg`, `discordapp.com`, `discordapp.net` and their subdomains, and `DIRECT` for everything
else. It's served by the launcher on `<port>+1`.

## Certificate trust per OS

| OS | Phoenix's TLS trust | What phoenix-mods does |
|---|---|---|
| Linux | system bundle, honors `SSL_CERT_FILE` | per-process bundle = system roots + mitmproxy CA |
| Windows | Windows certificate store | one-time `certutil -user -addstore Root` |
| macOS | Keychain (`SecTrust`) | one-time `security add-trusted-cert` into the login keychain |
