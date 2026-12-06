# macOS

> **Status:** tested on macOS 15 (Sequoia, x64 hackintosh): re-signing, certificate trust, PAC proxy
> routing and MessageLogger work. Notifications, `say` voices and autostart are still to be confirmed.

## 1. Get Discord Phoenix

With Node.js 24+ and [DiscordPhoenixPatcher](https://github.com/Vendicated/DiscordPhoenixPatcher):

```sh
node scripts/patchDesktop.ts --platform osx --output discord-phoenix-mac-x64
# Apple Silicon: add --architecture arm64
```

The output contains `Discord Development.app`. Keep it in a `discord-phoenix-mac-*` folder next to
`phoenix-mods`, or move the app to `/Applications`. Both are found automatically. Any other location
can be set in **Settings**.

Patching invalidates Discord's code signature. The launcher re-signs the app ad hoc
(`codesign --force --deep --sign -`) and removes the quarantine flag the first time it runs, so
macOS will open it.

## 2. Dependencies

```sh
python3 -m pip install --user PySide6   # Apple's python3 (3.9, from Xcode / Command Line Tools) is fine
brew install mitmproxy                   # or: uv tool install mitmproxy --with zstandard --with zstandard
```

The control panel and launcher need Python 3.9 or newer. mitmproxy brings its own newer Python
for the proxy addon, so Apple's bundled `python3` is enough.

## 3. Run

```sh
cd phoenix-mods
python3 gui.py --install
```

`--install` creates `~/Applications/Phoenix Mods.app`, which you can find in Launchpad and Spotlight.

### Trust the certificate (one time)

Phoenix on macOS checks certificates against the Keychain and has no per-process override. In
**Settings**, click **Trust certificate…** and enter your password. This adds mitmproxy's CA to
your login keychain as trusted for SSL. See [security.md](security.md). **Remove certificate**
undoes it.

### Set up proxy routing (one time)

The macOS build ignores `HTTPS_PROXY` and uses the **system proxy settings**. In **Settings**,
click **Set up proxy routing…** and enter your password. This points your network services
(Wi-Fi, Ethernet, HeliPort/itlwm, …) at a PAC file, `http://127.0.0.1:8791/proxy.pac`.

- The PAC only exists while modded Discord is running. It's served by the launcher.
- It sends only Discord's hosts to the proxy, and falls back to `DIRECT` if the proxy is down.
- While Phoenix Mods isn't running, macOS can't reach the PAC and everything connects directly.
- Discord in a browser also goes through the proxy while modded Discord is running. That's
  harmless.

**Remove proxy routing** restores whatever PAC setting you had before. If you change the proxy
port, run the setup again.

Then click **Launch Discord with mods**. Quit any running Phoenix first: an already-open
connection keeps bypassing the proxy until the app restarts.

**Launch with mods at login** installs a LaunchAgent at
`~/Library/LaunchAgents/dev.phoenix-mods.launch.plist`.

## Notes

- VcNarrator uses `say`. Set a voice name such as `Samantha` in its options if you like.
- Notifications are sent via `osascript`. The first one may ask for permission.
- Hackintosh: works the same, as long as the build matches your CPU (x64 vs arm64).

## Files

| What | Where |
|---|---|
| Config | `~/Library/Application Support/phoenix-mods/config.json` |
| Data | `~/Library/Application Support/phoenix-mods/data/` |
| Attachment cache | `~/Library/Caches/phoenix-mods/` |
| Logs, activity | `~/Library/Logs/phoenix-mods/` |
