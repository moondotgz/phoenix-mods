#!/usr/bin/env python3
"""Launch Discord Phoenix behind the local phoenix-mods proxy (Linux, Windows, macOS).

    python3 launcher.py [--delay SECONDS] [extra mitmdump args...]

Starts mitmdump with main.py, starts Discord with HTTPS_PROXY pointing at it, and stops the proxy
once Discord has exited (including after the updater restarts it).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mods import config as C  # noqa: E402
from mods import system as S  # noqa: E402

PIDFILE = os.path.join(C.STATE_DIR, "launch.pid")
PROXY_LOG = os.path.join(C.STATE_DIR, "mitmdump.log")
LAUNCH_LOG = os.path.join(C.STATE_DIR, "launcher.log")
WIN_PAC_PREV = os.path.join(C.STATE_DIR, "win-pac-previous.json")
ALLOW_HOSTS = r"^(.+\.)?(discord\.(com|gg)|discordapp\.(com|net))(:\d+)?$"


def say(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    if sys.stdout:
        print(line, flush=True)
    os.makedirs(C.STATE_DIR, exist_ok=True)
    with open(LAUNCH_LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def fail(title: str, body: str) -> int:
    say(f"error: {title}: {body}")
    S.notify(title, body)
    return 1


def launcher_running() -> bool:
    try:
        with open(PIDFILE) as f:
            pid = int(f.read().strip())
        return pid != os.getpid() and S.pid_alive(pid)
    except (OSError, ValueError):
        return False


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) == 0


def win_pac_on(port: int):
    """Windows: point the per-user proxy config at our PAC while Discord runs."""
    url = S.pac_url(port)
    prev = S.win_set_pac(url)
    if prev == url:  # left over from a run that didn't clean up: restore what was there before it
        try:
            with open(WIN_PAC_PREV) as f:
                prev = json.load(f)["previous"]
        except (OSError, ValueError, KeyError):
            prev = None
    with open(WIN_PAC_PREV, "w") as f:
        json.dump({"previous": prev}, f)
    return prev


def win_pac_off(prev) -> None:
    S.win_set_pac(None, previous=prev)
    try:
        os.remove(WIN_PAC_PREV)
    except OSError:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--delay", type=float, default=0, help="wait before starting (used at login)")
    args, extra = ap.parse_known_args(argv)
    os.makedirs(C.STATE_DIR, exist_ok=True)
    time.sleep(args.delay)

    cfg = C.load_file()["general"]
    port = int(cfg["port"])
    exe = S.find_discord(cfg["discord_path"])
    if not exe:
        return fail("Discord Phoenix not found", "Set its location in Phoenix Mods → Settings.")
    if launcher_running():
        return fail("Already running", "Discord is already running with mods.")
    if S.discord_pids():
        return fail("Discord is already running", "Close it first, then launch it with mods.")
    mitm = S.find_mitmdump()
    if not mitm:
        return fail("mitmproxy not installed", "Install it with: uv tool install mitmproxy --with zstandard")
    if not S.ensure_ca():
        return fail("No mitmproxy certificate", "mitmproxy couldn't create its certificate.")
    if not S.ca_trusted():
        return fail("Certificate not trusted yet", "Open Phoenix Mods → Settings → Trust certificate.")
    if not S.proxy_setup_done(port):
        return fail("Proxy routing not set up", "Open Phoenix Mods → Settings → Set up proxy routing.")
    for p in ([port, S.pac_port(port)] if S.uses_pac() else [port]):
        if port_open(p):
            return fail("Port in use", f"Something is already listening on 127.0.0.1:{p}.")

    env = {**os.environ, "HTTPS_PROXY": f"http://127.0.0.1:{port}", "HTTP_PROXY": f"http://127.0.0.1:{port}",
           "NO_PROXY": "localhost,127.0.0.1"}
    if S.LINUX:
        env["SSL_CERT_FILE"] = S.linux_ca_bundle()
    target = exe
    if cfg.get("load_sunbird"):
        target = S.find_sunbird()
        if not target:
            return fail("Sunbird isn't installed", "Install it from sunbird.tools, or turn off "
                        "\"Load Sunbird too\" in Phoenix Mods → Settings.")
    elif S.MACOS:  # Sunbird runs (and signs) its own copy of Discord
        bundle = S.app_bundle(exe)
        if bundle:
            ok, out = S.mac_prepare_app(bundle)
            if not ok:
                return fail("Couldn't re-sign Discord", out)

    pac = S.PacServer(port) if S.uses_pac() else None
    win_prev = win_pac_on(port) if S.WINDOWS else None
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))
    log = open(PROXY_LOG, "w", encoding="utf-8")
    proxy = S.popen([mitm, "--listen-host", "127.0.0.1", "-p", str(port),
                     "--set", f"allow_hosts={ALLOW_HOSTS}", "--set", "stream_large_bodies=50m",
                     "--set", "flow_detail=0", "--set", "termlog_verbosity=info",
                     "-s", os.path.join(S.REPO, "main.py"), *extra],
                    stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1"})
    try:
        for _ in range(150):
            if port_open(port):
                break
            if proxy.poll() is not None:
                log.flush()
                with open(PROXY_LOG, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                if "zstandard" in text:
                    return fail("mitmproxy is missing zstandard",
                                "Reinstall it with: uv tool install mitmproxy --with zstandard --force")
                return fail("Proxy failed to start", f"See {PROXY_LOG}")
            time.sleep(0.1)
        say(f"proxy on 127.0.0.1:{port}, starting {target}")
        discord = S.popen([target], env=env, cwd=os.path.dirname(target),
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        discord.wait()
        # The updater may restart Discord: keep the proxy up while any Discord process lives.
        gone_since = None
        while True:
            if S.discord_pids():
                gone_since = None
            elif gone_since is None:
                gone_since = time.time()
            elif time.time() - gone_since > 8:
                break
            time.sleep(1)
        say("Discord exited; stopping proxy")
        return 0
    finally:
        if S.WINDOWS:
            win_pac_off(win_prev)
        if pac:
            pac.close()
        proxy.terminate()
        try:
            proxy.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proxy.kill()
        log.close()
        try:
            os.remove(PIDFILE)
        except OSError:
            pass


def run() -> int:
    """main(), but an unexpected crash still ends up in launcher.log and a notification
    (under pythonw there is no console to show it)."""
    try:
        return main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        os.makedirs(C.STATE_DIR, exist_ok=True)
        with open(LAUNCH_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} crash:\n{traceback.format_exc()}\n")
        try:
            S.notify("Phoenix Mods launcher crashed", f"Details in {LAUNCH_LOG}")
        except Exception:
            pass
        if sys.stderr:
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(run())
