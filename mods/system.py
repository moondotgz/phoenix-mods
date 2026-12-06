"""Everything OS-specific: notifications, TTS, processes, autostart, menu entries, certificate trust.

Standard library only (imported by the GUI, the launcher and the mitmproxy addon).
"""

from __future__ import annotations

import glob
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import threading
import time

from . import config as C

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = not WINDOWS and not MACOS
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_NAME = "Phoenix Mods"

# Hide console windows for helper processes on Windows.
NO_WINDOW = 0x08000000 if WINDOWS else 0


def run(args, **kw) -> subprocess.CompletedProcess:
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    return subprocess.run(args, creationflags=NO_WINDOW, **kw)


def popen(args, **kw) -> subprocess.Popen:
    return subprocess.Popen(args, creationflags=NO_WINDOW, **kw)


# ---------------------------------------------------------------------------- Discord install

EXE_NAMES = {
    "win": ["DiscordDevelopment.exe", "Discord.exe"],
    "mac": ["Discord Development.app/Contents/MacOS/Discord Development",
            "Discord Phoenix.app/Contents/MacOS/Discord"],
    "linux": ["bin/DiscordDevelopment", "bin/discord-phoenix"],
}
OS_KEY = "win" if WINDOWS else "mac" if MACOS else "linux"


def find_discord(configured: str = "") -> str | None:
    """Path of the Discord Phoenix executable: configured path (file, folder or .app), else autodetect."""
    candidates = []
    if configured:
        candidates.append(os.path.expanduser(configured))
    parent = os.path.dirname(REPO)
    suffix = {"win": "win", "mac": "mac", "linux": "linux"}[OS_KEY]
    candidates += sorted(glob.glob(os.path.join(parent, f"discord-phoenix*{suffix}*")), reverse=True)
    if MACOS:
        candidates += ["/Applications", os.path.expanduser("~/Applications")]
    if WINDOWS:
        local = os.environ.get("LOCALAPPDATA", "")
        candidates += [os.path.join(local, "DiscordDevelopment"), os.path.join(local, "DiscordPhoenix")]
    for c in candidates:
        if os.path.isfile(c):
            return c
        if c.endswith(".app"):
            c = os.path.dirname(c)
        for name in EXE_NAMES[OS_KEY]:
            p = os.path.join(c, name)
            if os.path.isfile(p):
                return p
    return None


def app_bundle(exe: str) -> str | None:
    """macOS: the .app that contains exe."""
    i = exe.find(".app/")
    return exe[: i + 4] if i >= 0 else None


def find_mitmdump() -> str | None:
    exe = "mitmdump.exe" if WINDOWS else "mitmdump"
    return shutil.which("mitmdump") or next(
        (p for p in [os.path.expanduser(f"~/.local/bin/{exe}"),
                     os.path.join(os.environ.get("USERPROFILE", ""), ".local", "bin", exe)]
         if os.path.isfile(p)), None)


# ---------------------------------------------------------------------------- processes

PROCESS_MATCH = {
    "win": ["DiscordDevelopment.exe", "Discord.exe"],
    "mac": ["Discord Development.app/Contents/MacOS/Discord Development",
            "Discord Phoenix.app/Contents/MacOS/Discord",
            "Library/Application Support/Sunbird/"],  # Sunbird's re-signed copy of Discord
    "linux": ["bin/DiscordDevelopment", "bin/discord-phoenix"],
}


def find_sunbird() -> str | None:
    """Sunbird's own launcher (it loads its runtime into Discord), if installed."""
    if WINDOWS:
        candidates = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Sunbird", "sunbird.exe")]
    elif MACOS:
        candidates = [os.path.join(d, "Sunbird.app", "Contents", "MacOS", "sunbird")
                      for d in ("/Applications", os.path.expanduser("~/Applications"))]
    else:
        data = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
        candidates = [os.path.join(data, "sunbird", "sunbird")]
    return next((c for c in candidates if os.path.isfile(c)), None)


def discord_pids() -> list[int]:
    pids = []
    if WINDOWS:
        for name in PROCESS_MATCH["win"]:
            out = run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"]).stdout
            for line in out.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) > 1 and parts[0].lower() == name.lower() and parts[1].isdigit():
                    pids.append(int(parts[1]))
        return pids
    for pattern in PROCESS_MATCH[OS_KEY]:
        out = run(["pgrep", "-f", pattern]).stdout
        pids += [int(p) for p in out.split() if p.isdigit() and int(p) != os.getpid()]
    return sorted(set(pids))


def pid_alive(pid: int) -> bool:
    if WINDOWS:  # os.kill(pid, 0) would *terminate* the process on Windows
        out = run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]).stdout
        return f'"{pid}"' in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def stop_discord() -> None:
    if WINDOWS:
        for name in PROCESS_MATCH["win"]:
            run(["taskkill", "/IM", name])  # graceful (WM_CLOSE); no /F
        return
    for pid in discord_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def detached_python(script: str, *args: str) -> None:
    """Start a Python script fully detached from the caller (survives the GUI closing)."""
    py = sys.executable
    if WINDOWS:
        pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
        py = pyw if os.path.isfile(pyw) else py
        flags = 0x00000008 | 0x00000200 | NO_WINDOW  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        subprocess.Popen([py, script, *args], creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen([py, script, *args], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------------------- notifications

def icon_path() -> str | None:
    exe = find_discord(C.load_file()["general"]["discord_path"])
    if not exe:
        return None
    root = os.path.dirname(os.path.dirname(exe)) if LINUX else os.path.dirname(exe)
    for p in [os.path.join(root, "share/icons/hicolor/256x256/apps/com.discord.libdiscord.png"),
              os.path.join(root, "app.ico")]:
        if os.path.isfile(p):
            return p
    return None


_PS_TOAST = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml('<toast><visual><binding template="ToastGeneric"><text/><text/></binding></visual></toast>')
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode($env:PM_TITLE)) > $null
$t.Item(1).AppendChild($x.CreateTextNode($env:PM_BODY)) > $null
$aumid = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($aumid).Show(
    [Windows.UI.Notifications.ToastNotification]::new($x))
"""


def notify(title: str, body: str) -> None:
    """Native desktop notification. Text goes through env vars, never through a shell/script string."""
    env = {**os.environ, "PM_TITLE": title, "PM_BODY": body}
    try:
        if WINDOWS:
            popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TOAST], env=env,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif MACOS:
            popen(["osascript", "-e",
                   'display notification (system attribute "PM_BODY") with title (system attribute "PM_TITLE")'],
                  env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            args = ["notify-send", "-a", APP_NAME]
            if (icon := icon_path()):
                args += ["-i", icon]
            popen(args + [title, body], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ---------------------------------------------------------------------------- text to speech

_PS_SPEAK = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
while (($line = [Console]::In.ReadLine()) -ne $null) {
    $p = $line -split "`t", 3
    $s.Volume = [int]$p[0]; $s.Rate = [int]$p[1]; $s.Speak($p[2])
}
"""


class SystemVoice:
    """espeak-ng (Linux), SAPI via one long-lived PowerShell (Windows), `say` (macOS)."""

    def __init__(self):
        self._ps = None
        self._lock = threading.Lock()

    def speak(self, text: str, volume: float, rate: float, voice: str = "") -> None:
        """Blocking. volume and rate: 1.0 = normal."""
        text = " ".join(text.split())
        if WINDOWS:
            with self._lock:
                if self._ps is None or self._ps.poll() is not None:
                    self._ps = popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_SPEAK],
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, text=True)
                vol = max(0, min(100, int(100 * volume)))
                sapi_rate = max(-10, min(10, round((rate - 1) * 10)))
                self._ps.stdin.write(f"{vol}\t{sapi_rate}\t{text}\n")
                self._ps.stdin.flush()
        elif MACOS:
            args = ["say", "-r", str(int(175 * rate))]
            if voice:
                args += ["-v", voice]
            run(args + ["--", f"[[volm {max(0.0, min(1.0, volume)):.2f}]] {text}"], timeout=60)
        else:
            run(["espeak-ng", "-v", voice or "en", "-a", str(int(100 * volume)),
                 "-s", str(int(175 * rate)), "--", text], timeout=60)


# ---------------------------------------------------------------------------- certificate trust

MITM_DIR = os.path.expanduser("~/.mitmproxy")
CA_PEM = os.path.join(MITM_DIR, "mitmproxy-ca-cert.pem")
CA_CER = os.path.join(MITM_DIR, "mitmproxy-ca-cert.cer")
LOGIN_KEYCHAIN = os.path.expanduser("~/Library/Keychains/login.keychain-db")


def ensure_ca() -> bool:
    """mitmproxy creates its CA the first time it starts."""
    if os.path.isfile(CA_PEM):
        return True
    mitm = find_mitmdump()
    if not mitm:
        return False
    # The first start of a fresh install can be slow (bytecode compile, Gatekeeper/Defender scans),
    # so wait for the file instead of a fixed short timeout.
    proc = popen([mitm, "--listen-host", "127.0.0.1", "-p", "0"],
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(600):  # up to 60 s
            if os.path.isfile(CA_PEM) or proc.poll() is not None:
                break
            time.sleep(0.1)
        time.sleep(0.5)  # let it finish writing the other formats (.cer, .p12)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    return os.path.isfile(CA_PEM)


def needs_trust_step() -> bool:
    """Linux trusts the CA per-process via SSL_CERT_FILE; Windows/macOS need the user's cert store."""
    return not LINUX


def ca_trusted() -> bool:
    if LINUX:
        return True
    if not os.path.isfile(CA_PEM):
        return False
    if WINDOWS:
        out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                   "(Get-ChildItem Cert:\\CurrentUser\\Root | Where-Object Subject -like '*CN=mitmproxy*').Count"]).stdout
        return out.strip() not in ("", "0")
    return run(["security", "verify-cert", "-c", CA_PEM, "-L", "-p", "ssl"]).returncode == 0


def trust_ca() -> tuple[bool, str]:
    """Add mitmproxy's CA to the user's trust store. Shows the OS confirmation (dialog / password)."""
    if LINUX:
        return True, "Not needed on Linux."
    if not find_mitmdump():
        return False, "mitmdump wasn't found. Install it with: uv tool install mitmproxy --with zstandard"
    if not ensure_ca():
        return False, (f"mitmdump didn't create its certificate ({CA_PEM}). Run it once in a terminal, "
                       "wait until it says it's listening, press Ctrl+C, then try again.")
    if WINDOWS:
        r = run(["certutil", "-user", "-addstore", "Root", CA_CER])
    else:
        r = run(["security", "add-trusted-cert", "-r", "trustRoot", "-p", "ssl", "-k", LOGIN_KEYCHAIN, CA_PEM])
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-500:]


def untrust_ca() -> tuple[bool, str]:
    if LINUX:
        return True, "Nothing to remove on Linux."
    if WINDOWS:
        r = run(["certutil", "-user", "-delstore", "Root", "mitmproxy"])
    else:
        run(["security", "remove-trusted-cert", CA_PEM])
        r = run(["security", "delete-certificate", "-c", "mitmproxy", LOGIN_KEYCHAIN])
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-500:]


def linux_ca_bundle() -> str:
    """System roots + mitmproxy CA, for SSL_CERT_FILE (trusted by the Discord process only)."""
    out = os.path.join(C.STATE_DIR, "ca-bundle.pem")
    for f in ["/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem"]:
        if os.path.isfile(f):
            with open(f, "rb") as a, open(CA_PEM, "rb") as b, open(out, "wb") as o:
                o.write(a.read() + b"\n" + b.read())
            return out
    raise RuntimeError("no system CA bundle found")


# ---------------------------------------------------------------------------- proxy routing (PAC)
#
# Linux Phoenix honors HTTPS_PROXY. The macOS build reads the *system* proxy settings instead (and the
# Windows build can, too), so there we route it with a PAC file served on 127.0.0.1 while modded
# Discord runs. The PAC only sends Discord hosts to the proxy, with DIRECT as fallback: when the
# proxy isn't running, the PAC isn't reachable either and everything connects directly.

PAC_HOSTS = ["discord.com", "discord.gg", "discordapp.com", "discordapp.net"]
PAC_STATE = os.path.join(C.DATA_DIR, "pac-previous.json")


def pac_port(proxy_port: int) -> int:
    return proxy_port + 1


def pac_url(proxy_port: int) -> str:
    return f"http://127.0.0.1:{pac_port(proxy_port)}/proxy.pac"


def pac_text(proxy_port: int) -> str:
    cond = " ||\n        ".join(f'host == "{h}" || dnsDomainIs(host, ".{h}")' for h in PAC_HOSTS)
    return ("function FindProxyForURL(url, host) {\n"
            f"    if ({cond})\n"
            f'        return "PROXY 127.0.0.1:{proxy_port}; DIRECT";\n'
            '    return "DIRECT";\n}\n')


class PacServer:
    """Serves the PAC file on 127.0.0.1 in a background thread."""

    def __init__(self, proxy_port: int):
        import http.server

        body = pac_text(proxy_port).encode()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ns-proxy-autoconfig")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", pac_port(proxy_port)), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="pac").start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def uses_pac() -> bool:
    return not LINUX


def needs_proxy_setup() -> bool:
    """macOS needs a one-time (admin) change to point network services at our PAC URL."""
    return MACOS


def _mac_services() -> list[str]:
    out = run(["networksetup", "-listallnetworkservices"]).stdout.splitlines()
    return [s for s in out[1:] if s.strip() and not s.startswith("*")]  # "*" = disabled service


def proxy_setup_done(proxy_port: int) -> bool:
    if not MACOS:
        return True
    url = pac_url(proxy_port)
    for svc in _mac_services():
        out = run(["networksetup", "-getautoproxyurl", svc]).stdout
        if f"URL: {url}" in out and "Enabled: Yes" in out:
            return True
    return False


def _osascript_admin(commands: list[list[str]]) -> tuple[bool, str]:
    """Run commands as admin through the standard macOS password dialog."""
    import shlex
    script = "; ".join(shlex.join(c) for c in commands)
    applescript = 'do shell script (system attribute "PM_CMD") with administrator privileges'
    r = run(["osascript", "-e", applescript], env={**os.environ, "PM_CMD": script}, timeout=300)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-500:]


def setup_proxy(proxy_port: int) -> tuple[bool, str]:
    """macOS: point every enabled network service at our PAC URL (remembering what was there)."""
    if not MACOS:
        return True, "Not needed on this OS."
    import json
    services = _mac_services()
    previous = {}
    for svc in services:
        out = run(["networksetup", "-getautoproxyurl", svc]).stdout
        url = next((l[5:].strip() for l in out.splitlines() if l.startswith("URL: ")), "(null)")
        previous[svc] = {"url": url, "enabled": "Enabled: Yes" in out}
    if not os.path.exists(PAC_STATE):  # keep the user's original settings across re-setups
        os.makedirs(os.path.dirname(PAC_STATE), exist_ok=True)
        with open(PAC_STATE, "w") as f:
            json.dump(previous, f)
    url = pac_url(proxy_port)
    cmds = []
    for svc in services:
        cmds += [["networksetup", "-setautoproxyurl", svc, url], ["networksetup", "-setautoproxystate", svc, "on"]]
    return _osascript_admin(cmds)


def remove_proxy_setup() -> tuple[bool, str]:
    if not MACOS:
        return True, "Nothing to remove on this OS."
    import json
    try:
        with open(PAC_STATE) as f:
            previous = json.load(f)
    except (OSError, ValueError):
        previous = {}
    cmds = []
    for svc in _mac_services():
        prev = previous.get(svc, {"url": "(null)", "enabled": False})
        if prev["url"] not in ("(null)", "") and prev["enabled"]:
            cmds += [["networksetup", "-setautoproxyurl", svc, prev["url"]],
                     ["networksetup", "-setautoproxystate", svc, "on"]]
        else:
            cmds.append(["networksetup", "-setautoproxystate", svc, "off"])
    ok, out = _osascript_admin(cmds)
    if ok:
        try:
            os.remove(PAC_STATE)
        except OSError:
            pass
    return ok, out


# Windows: per-user, no admin. Set while Discord runs, restored afterwards.
_WIN_INET = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"


def _win_refresh_proxy() -> None:
    import ctypes
    wininet = ctypes.windll.wininet
    wininet.InternetSetOptionW(0, 39, 0, 0)  # INTERNET_OPTION_SETTINGS_CHANGED
    wininet.InternetSetOptionW(0, 37, 0, 0)  # INTERNET_OPTION_REFRESH


def win_set_pac(url: str | None, previous=None):
    """Set AutoConfigURL (url) or restore `previous` (url=None). Returns the value that was there."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_INET, 0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
        try:
            old = winreg.QueryValueEx(k, "AutoConfigURL")[0]
        except FileNotFoundError:
            old = None
        value = url if url is not None else previous
        if value is None:
            try:
                winreg.DeleteValue(k, "AutoConfigURL")
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(k, "AutoConfigURL", 0, winreg.REG_SZ, value)
    _win_refresh_proxy()
    return old


# ---------------------------------------------------------------------------- macOS app preparation

def mac_prepare_app(bundle: str) -> tuple[bool, str]:
    """The patcher invalidates Discord's signature: re-sign ad hoc and drop the quarantine flag."""
    if run(["codesign", "--verify", "--deep", bundle]).returncode == 0:
        return True, "signature ok"
    run(["xattr", "-dr", "com.apple.quarantine", bundle])
    r = run(["codesign", "--force", "--deep", "--sign", "-", bundle], timeout=300)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-500:]


# ---------------------------------------------------------------------------- autostart & menu entry

def _pythonw() -> str:
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pyw if WINDOWS and os.path.isfile(pyw) else sys.executable


def _win_shortcut(path: str, target: str, args: str, icon: str | None = None) -> bool:
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:PM_LNK);"
              "$s.TargetPath=$env:PM_TARGET;$s.Arguments=$env:PM_ARGS;$s.WorkingDirectory=$env:PM_DIR;"
              "if($env:PM_ICON){$s.IconLocation=$env:PM_ICON};$s.Save()")
    env = {**os.environ, "PM_LNK": path, "PM_TARGET": target, "PM_ARGS": args, "PM_DIR": REPO,
           "PM_ICON": icon or ""}
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env).returncode == 0


def _startup_dir() -> str:
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def autostart_path() -> str:
    if WINDOWS:
        return os.path.join(_startup_dir(), f"{APP_NAME}.lnk")
    if MACOS:
        return os.path.expanduser("~/Library/LaunchAgents/dev.phoenix-mods.launch.plist")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                        "autostart", "phoenix-mods.desktop")


def autostart_enabled() -> bool:
    return os.path.exists(autostart_path())


def set_autostart(on: bool) -> None:
    path = autostart_path()
    launcher = os.path.join(REPO, "launcher.py")
    if not on:
        if MACOS and os.path.exists(path):
            run(["launchctl", "bootout", f"gui/{os.getuid()}", path])
        try:
            os.remove(path)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if WINDOWS:
        _win_shortcut(path, _pythonw(), f'"{launcher}" --delay 5')
    elif MACOS:
        with open(path, "wb") as f:
            plistlib.dump({"Label": "dev.phoenix-mods.launch",
                           "ProgramArguments": [sys.executable, launcher, "--delay", "5"],
                           "RunAtLoad": True, "ProcessType": "Interactive"}, f)
    else:
        with open(path, "w") as f:
            f.write(_desktop_entry("Discord Phoenix (mods)", f"{sys.executable} {launcher} --delay 5",
                                   "Launch Discord Phoenix with phoenix-mods at login"))


def _desktop_entry(name: str, exec_: str, comment: str, actions: str = "") -> str:
    icon = icon_path()
    return ("[Desktop Entry]\nType=Application\n"
            f"Name={name}\nComment={comment}\nExec={exec_}\n"
            + (f"Icon={icon}\n" if icon else "")
            + "Terminal=false\nCategories=Network;InstantMessaging;\nStartupWMClass=phoenix-mods\n" + actions)


def install_menu_entry() -> str:
    """App-menu / Start-menu / ~/Applications entry for the control panel."""
    gui = os.path.join(REPO, "gui.py")
    launcher = os.path.join(REPO, "launcher.py")
    if WINDOWS:
        menu = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
        _win_shortcut(os.path.join(menu, f"{APP_NAME}.lnk"), _pythonw(), f'"{gui}"', icon_path())
        _win_shortcut(os.path.join(menu, "Discord Phoenix (mods).lnk"), _pythonw(), f'"{launcher}"', icon_path())
        return menu
    if MACOS:
        app = os.path.expanduser(f"~/Applications/{APP_NAME}.app")
        os.makedirs(os.path.join(app, "Contents", "MacOS"), exist_ok=True)
        exe = os.path.join(app, "Contents", "MacOS", "phoenix-mods")
        with open(exe, "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{gui}"\n')
        os.chmod(exe, 0o755)
        with open(os.path.join(app, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleName": APP_NAME, "CFBundleIdentifier": "dev.phoenix-mods.gui",
                           "CFBundleExecutable": "phoenix-mods", "CFBundlePackageType": "APPL",
                           "LSUIElement": False}, f)
        return app
    path = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")),
                        "applications", "phoenix-mods.desktop")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(_desktop_entry(APP_NAME, f"{sys.executable} {gui}",
                               "Toggle plugins and launch Discord Phoenix with mods",
                               "Actions=launch;\n\n[Desktop Action launch]\nName=Launch Discord with mods\n"
                               f"Exec={sys.executable} {launcher}\n"))
    return path
