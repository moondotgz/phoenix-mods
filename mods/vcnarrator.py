"""VcNarrator: speak joins/leaves/mutes/deafens in your current voice channel."""

from __future__ import annotations

import json
import queue
import re
import shutil
import subprocess
import threading

from . import system
from .common import Plugin, log, user_name


class Speaker:
    def __init__(self):
        self.q: queue.Queue = queue.Queue(maxsize=8)
        self.voice = system.SystemVoice()
        threading.Thread(target=self._run, daemon=True, name="vcnarrator-tts").start()

    def say(self, text: str, opts: dict) -> None:
        try:
            self.q.put_nowait((text, dict(opts)))
        except queue.Full:
            pass  # don't build up a backlog of stale announcements

    def _run(self):
        while True:
            text, o = self.q.get()
            try:
                if o["engine"] == "piper" and o["piper_model"] and shutil.which("piper"):
                    self._piper(text, o)
                else:
                    self.voice.speak(text, float(o["volume"]), float(o["rate"]), o["espeak_voice"])
            except Exception as e:
                log.warning(f"vcnarrator: TTS failed: {e}")

    @staticmethod
    def _piper(text: str, o: dict) -> None:
        model = o["piper_model"]
        rate = 22050
        try:
            with open(model + ".json") as f:
                rate = json.load(f)["audio"]["sample_rate"]
        except (OSError, ValueError, KeyError):
            pass
        piper = subprocess.Popen(["piper", "--model", model, "--output_raw",
                                  "--length_scale", str(1 / max(0.1, float(o["rate"])))],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        play = subprocess.Popen(["paplay", "--raw", f"--rate={rate}", "--format=s16le", "--channels=1",
                                 f"--volume={int(65536 * float(o['volume']))}"],
                                stdin=piper.stdout, stderr=subprocess.DEVNULL)
        piper.stdin.write(text.encode())
        piper.stdin.close()
        play.wait(timeout=60)


class VcNarrator(Plugin):
    id = "vcnarrator"
    events = {"READY", "GUILD_CREATE", "VOICE_STATE_UPDATE"}

    def __init__(self, host):
        super().__init__(host)
        self.voice: dict[str, dict] = {}  # user id -> {"channel_id", "mute", "deaf"}
        self.speaker = Speaker()

    @staticmethod
    def _vs(v: dict) -> dict:
        return {"channel_id": v.get("channel_id"),
                "mute": bool(v.get("self_mute") or v.get("mute")),
                "deaf": bool(v.get("self_deaf") or v.get("deaf"))}

    def _name(self, uid: str, d: dict) -> str:
        if uid == self.state.self_id and not self.opts["say_own_name"]:
            return "you"
        member = d.get("member") or {}
        name = member.get("nick") or user_name(member.get("user")) or self.state.users.get(uid) or "someone"
        if self.opts["latin_only"]:
            name = re.sub(r"[^A-Za-z0-9 ]", "", name).strip() or "someone"
        return name

    def _say(self, key: str, uid: str, d: dict, channel_id=None) -> None:
        if uid == self.state.self_id and not self.opts["narrate_self"]:
            return
        text = self.opts[key].replace("{{USER}}", self._name(uid, d))
        text = text.replace("{{CHANNEL}}", self.state.channel_name(channel_id) if channel_id else "")
        self.speaker.say(text, self.opts)

    def on_dispatch(self, p):
        t, d = p["t"], p["d"] or {}
        if t in ("READY", "GUILD_CREATE"):
            guilds = (d.get("guilds") or []) if t == "READY" else [d]
            for g in guilds:
                for v in g.get("voice_states") or []:
                    self.voice[v["user_id"]] = self._vs(v)
            return None

        uid = d.get("user_id")
        if not uid:
            return None
        self.state.add_user((d.get("member") or {}).get("user"))
        old = self.voice.get(uid, {"channel_id": None, "mute": False, "deaf": False})
        new = self._vs(d)
        if new["channel_id"]:
            self.voice[uid] = new
        else:
            self.voice.pop(uid, None)

        me = self.state.self_id
        mine = (self.voice.get(me) or {}).get("channel_id")
        if uid == me:
            if old["channel_id"] != new["channel_id"]:
                if new["channel_id"] and old["channel_id"]:
                    self._say("move_message", uid, d, new["channel_id"])
                elif new["channel_id"]:
                    self._say("join_message", uid, d, new["channel_id"])
                else:
                    self._say("leave_message", uid, d, old["channel_id"])
                return None
        else:
            was_here = mine and old["channel_id"] == mine
            is_here = mine and new["channel_id"] == mine
            if is_here and not was_here:
                self._say("join_message", uid, d, mine)
                return None
            if was_here and not is_here:
                self._say("leave_message", uid, d, mine)
                return None
            if not is_here:
                return None
        if old["deaf"] != new["deaf"]:
            self._say("deafen_message" if new["deaf"] else "undeafen_message", uid, d)
        elif old["mute"] != new["mute"]:
            self._say("mute_message" if new["mute"] else "unmute_message", uid, d)
        return None
