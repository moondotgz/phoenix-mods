# Troubleshooting

Start with the control panel's **Proxy log** tab, and `launcher.log` in the logs folder.

**"Discord is already running"**
: Phoenix was started without mods (or its own autostart beat ours). Quit it fully, then launch
  from Phoenix Mods. If Phoenix has an "open on startup" setting, turn it off and use **Launch
  with mods at login** instead.

**Phoenix says it can't connect / shows a network error**
: The certificate isn't trusted. On Windows and macOS, check **Settings** → Certificate: trusted. On
  Linux, check that a system CA bundle exists (`/etc/ssl/certs/ca-certificates.crt` or similar).

**Proxy log shows no Discord traffic (only "proxy listening")**
: Phoenix isn't using the proxy. macOS: run **Settings → Set up proxy routing**. Windows: check
  that nothing else manages your proxy settings (VPN clients, corporate policy). On both, fully
  quit Discord and launch it from Phoenix Mods: connections that were already open keep
  bypassing the proxy.

**"Proxy failed to start" / `No module named 'zstandard'` in the proxy log**
: mitmproxy was installed without zstandard, which is needed to decode the gateway stream:
  `uv tool install mitmproxy --with zstandard --force`. With Homebrew's mitmproxy, use the uv
  install instead.

**"Port in use"**
: Something else is on 127.0.0.1:8790 (or 8791 for the PAC on Windows/macOS). Change **Settings → Proxy port**.

**Messages stop updating / the client reconnects in a loop**
: Look for `gateway decompress failed` in the proxy log. That means the gateway format changed
  (e.g. a new compression mode). Turning plugins off won't help, because the codec always runs.
  Launch Phoenix directly, without mods, and open an issue with the log lines (no message content
  is ever logged).

**Deleted message not kept**
: Only messages the proxy saw before deletion can be kept. If the proxy log says
  `messagelogger: kept 1 deleted message(s)` but it still vanished, please open an issue. Also check that the channel, server
  or user isn't in MessageLogger's ignore lists, and whether **Ignore my own messages** is on.

**No notifications**
: Linux: install `libnotify` (`notify-send`). macOS: allow notifications for Script Editor /
  osascript. Windows: check Focus Assist / Do Not Disturb.

**No speech**
: Linux: install `espeak-ng`. With piper, check the model path and that `paplay` exists.

**macOS: Phoenix crashes right after opening (even without mods)**
: The crash report shows `SIGKILL (Code Signature Invalid)` / "memory corruption was found in
  executable text". The patcher modified the binary, so its signature no longer matches. Launching
  through Phoenix Mods re-signs it automatically. To run it directly, re-sign it yourself (next entry).

**macOS: "app is damaged" / won't open**
: The launcher re-signs the app ad hoc. If that failed, run
  `codesign --force --deep --sign - "Discord Development.app"` and
  `xattr -dr com.apple.quarantine "Discord Development.app"` yourself.

**A plugin broke after a Discord update**
: Disable that plugin in the control panel. Changes apply live. Then open an issue.
