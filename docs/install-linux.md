# Linux

Tested on CachyOS (Arch) with KDE Plasma. Other distros and desktops should work.

## 1. Get Discord Phoenix

With Node.js 24+ and [DiscordPhoenixPatcher](https://github.com/Vendicated/DiscordPhoenixPatcher):

```sh
node scripts/patchDesktop.ts --platform linux --output discord-phoenix-linux-x64
```

Put the output folder next to your `phoenix-mods` checkout and it's found automatically. Otherwise,
set its path in the control panel under **Settings**.

## 2. Dependencies

```sh
# control panel
sudo pacman -S pyside6            # Arch
sudo apt install python3-pyside6  # Debian/Ubuntu (24.04+)
# or: python3 -m pip install --user PySide6

# proxy
uv tool install mitmproxy --with zstandard   # https://docs.astral.sh/uv/
# or: pipx install mitmproxy && pipx inject mitmproxy zstandard
```

Optional:

- `notify-send` (libnotify) for notifications. Most desktops ship it.
- `espeak-ng` for VcNarrator, or `piper` + a voice model for nicer speech.

## 3. Run

```sh
cd phoenix-mods
python3 gui.py --install
```

`--install` adds **Phoenix Mods** to your app menu. Its right-click menu has
**Launch Discord with mods**.

There's no certificate step on Linux. The launcher passes Phoenix a CA bundle through
`SSL_CERT_FILE`, so only the Discord process trusts mitmproxy's certificate.

**Launch with mods at login** creates `~/.config/autostart/phoenix-mods.desktop`.

Command line, without the GUI:

```sh
python3 launcher.py           # or ./launch.sh
```

## Files

| What | Where |
|---|---|
| Config | `~/.config/phoenix-mods/config.json` |
| Message log, relationship snapshots | `~/.local/share/phoenix-mods/` |
| Attachment cache | `~/.cache/phoenix-mods/attachments/` |
| Logs, activity | `~/.local/state/phoenix-mods/` |
