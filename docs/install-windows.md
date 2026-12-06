# Windows

> **Status:** tested on Windows 11 25H2 (build 26200): launching, certificate trust, the proxy and
> MessageLogger work. Notifications, VcNarrator voices and autostart are still to be confirmed.

## 1. Get Discord Phoenix

With Node.js 24+ and [DiscordPhoenixPatcher](https://github.com/Vendicated/DiscordPhoenixPatcher):

```powershell
node scripts\patchDesktop.ts --platform win --output discord-phoenix-win-x64
```

Put the `discord-phoenix-win-x64` folder next to your `phoenix-mods` folder, or set its path later in
the control panel. The executable inside is `DiscordDevelopment.exe`.

## 2. Dependencies

1. **Python 3.9+** from [python.org](https://www.python.org/downloads/windows/). Tick "Add python.exe to PATH".
2. **PySide6:**
   ```powershell
   py -m pip install PySide6
   ```
3. **mitmproxy:**
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   uv tool install mitmproxy --with zstandard
   ```
   The official mitmproxy installer from mitmproxy.org works too, as long as `mitmdump` ends up on PATH.

## 3. Run

```powershell
cd phoenix-mods
py gui.py --install
```

`--install` adds **Phoenix Mods** and **Discord Phoenix (mods)** to the Start menu.

### Trust the certificate (one time)

Phoenix on Windows checks certificates against the Windows certificate store and has no
per-process override. In **Settings**, click **Trust certificate…**. Windows shows a security
warning: confirm it. This adds mitmproxy's CA to *your user's* trusted root store
(`certutil -user -addstore Root`). See [security.md](security.md) for what that means.
**Remove certificate** undoes it.

Then click **Launch Discord with mods**.

While modded Discord runs, the launcher also sets your user's proxy auto-config (the per-user
`AutoConfigURL` registry value, no admin needed) to a PAC file on `127.0.0.1` that only routes
Discord's hosts. On exit it restores whatever was there before. This covers the case where
Phoenix uses the Windows proxy settings instead of `HTTPS_PROXY`.

**Launch with mods at login** creates a shortcut in your Startup folder
(`shell:startup`).

## Notes

- VcNarrator uses the built-in Windows voices (SAPI), so there's nothing to install.
  Notifications are standard Windows toasts.
- Command line without the GUI: `py launcher.py`.

## Files

| What | Where |
|---|---|
| Config | `%APPDATA%\phoenix-mods\config.json` |
| Data (message log, snapshots) | `%LOCALAPPDATA%\phoenix-mods\data\` |
| Attachment cache | `%LOCALAPPDATA%\phoenix-mods\cache\` |
| Logs, activity | `%LOCALAPPDATA%\phoenix-mods\logs\` |
