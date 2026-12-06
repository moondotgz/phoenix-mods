"""Plugin schema + config file handling. No third-party deps: imported by the GUI too."""

from __future__ import annotations

import copy
import json
import os

import sys


def _dirs() -> tuple[str, str, str, str]:
    """(config, data, state/logs, cache) for this OS."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
        local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
        base = os.path.join(local, "phoenix-mods")
        return (os.path.join(roaming, "phoenix-mods"), os.path.join(base, "data"),
                os.path.join(base, "logs"), os.path.join(base, "cache"))
    if sys.platform == "darwin":
        support = os.path.join(home, "Library", "Application Support", "phoenix-mods")
        return (support, os.path.join(support, "data"), os.path.join(home, "Library", "Logs", "phoenix-mods"),
                os.path.join(home, "Library", "Caches", "phoenix-mods"))
    env = os.environ.get
    return (os.path.join(env("XDG_CONFIG_HOME", os.path.join(home, ".config")), "phoenix-mods"),
            os.path.join(env("XDG_DATA_HOME", os.path.join(home, ".local", "share")), "phoenix-mods"),
            os.path.join(env("XDG_STATE_HOME", os.path.join(home, ".local", "state")), "phoenix-mods"),
            os.path.join(env("XDG_CACHE_HOME", os.path.join(home, ".cache")), "phoenix-mods"))


CONFIG_DIR, DATA_DIR, STATE_DIR, CACHE_DIR = _dirs()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
ACTIVITY_LOG = os.path.join(STATE_DIR, "activity.jsonl")


def opt(key, default, label, kind=None, choices=None, help=""):
    return {"key": key, "default": default, "label": label,
            "kind": kind or type(default).__name__, "choices": choices, "help": help}


# Not a plugin: app-wide settings (no enable toggle).
GENERAL = {
    "id": "general", "name": "Settings",
    "desc": "Where Discord Phoenix is, and how the local proxy runs.",
    "options": [
        opt("discord_path", "", "Discord Phoenix location", "path",
            help="The app folder, executable or .app. Leave empty to autodetect a discord-phoenix-* folder "
                 "next to phoenix-mods."),
        opt("port", 8790, "Proxy port", help="Local port on 127.0.0.1. Takes effect on next launch."),
        opt("load_sunbird", False, "Load Sunbird too",
            help="Start Discord through Sunbird's launcher (https://sunbird.tools, install it first), so you "
                 "get Sunbird's in-client plugins and these proxy plugins together. Turn off one of the two "
                 "MessageLoggers so messages aren't marked twice."),
    ],
}

# Order here is the order in the GUI.
SCHEMA = [
    {
        "id": "messagelogger", "name": "MessageLogger", "default": True,
        "desc": "Keeps deleted messages visible and shows edit history. Saved locally, so it survives restarts.",
        "options": [
            opt("ignore_self", False, "Ignore my own messages"),
            opt("ignore_bots", False, "Ignore bots"),
            opt("log_deletes", True, "Log deletes"),
            opt("log_edits", True, "Log edits"),
            opt("log_deleted_attachments", True, "Keep deleted attachments",
                help="Images/files you've seen are cached locally and served when the original is deleted."),
            opt("attachment_cache_mb", 1024, "Attachment cache size (MB)"),
            opt("ignore_users", "", "Ignored user IDs", help="Comma-separated"),
            opt("ignore_channels", "", "Ignored channel IDs", help="Comma-separated"),
            opt("ignore_guilds", "", "Ignored server IDs", help="Comma-separated"),
            opt("deleted_marker", "-# 🗑️ deleted", "Deleted marker line"),
            opt("edited_marker", "-# ✏️ was: ", "Edit history prefix"),
        ],
    },
    {
        "id": "relationshipnotifier", "name": "RelationshipNotifier", "default": True,
        "desc": "Desktop notification when you're unfriended, removed from a server or group, "
                "or a friend request is cancelled. Also catches things that happened while you were offline.",
        "options": [
            opt("friends", True, "Friend removals"),
            opt("friend_request_cancels", True, "Friend request cancels"),
            opt("servers", True, "Server removals (kick / ban / deletion)"),
            opt("groups", True, "Group DM removals"),
            opt("offline_removals", True, "Report removals that happened while offline"),
        ],
    },
    {
        "id": "vcnarrator", "name": "VcNarrator", "default": True,
        "desc": "Speaks voice channel joins, leaves, mutes and deafens for the channel you're in.",
        "options": [
            opt("engine", "system", "TTS engine", "choice", ["system", "piper"],
                help="system: espeak-ng on Linux, Windows voices (SAPI), macOS `say`. piper: local neural TTS."),
            opt("piper_model", "", "Piper voice model (.onnx)", "path"),
            opt("espeak_voice", "", "Voice name (system engine)",
                help="espeak-ng voice (e.g. en-us) or macOS voice (e.g. Samantha). Empty = default."),
            opt("volume", 1.0, "Volume"),
            opt("rate", 1.0, "Speed"),
            opt("say_own_name", False, "Say my own name (instead of \"you\")"),
            opt("latin_only", False, "Strip non-latin characters from names"),
            opt("narrate_self", True, "Narrate my own actions"),
            opt("join_message", "{{USER}} joined", "Join message"),
            opt("leave_message", "{{USER}} left", "Leave message"),
            opt("move_message", "{{USER}} moved to {{CHANNEL}}", "Own move message"),
            opt("mute_message", "{{USER}} muted", "Mute message"),
            opt("unmute_message", "{{USER}} unmuted", "Unmute message"),
            opt("deafen_message", "{{USER}} deafened", "Deafen message"),
            opt("undeafen_message", "{{USER}} undeafened", "Undeafen message"),
        ],
    },
    {
        "id": "clearurls", "name": "ClearURLs", "default": True,
        "desc": "Removes tracking parameters (utm_*, fbclid, si, …) from links in messages you send.",
        "options": [],
    },
    {
        "id": "anonymisefilenames", "name": "AnonymiseFileNames", "default": True,
        "desc": "Renames files you upload. The extension is kept.",
        "options": [
            opt("method", "random", "Method", "choice", ["random", "consistent", "timestamp"]),
            opt("random_length", 7, "Random name length"),
            opt("consistent_name", "image", "Consistent name"),
        ],
    },
    {
        "id": "notrack", "name": "NoTrack", "default": True,
        "desc": "Blocks Discord's analytics / telemetry requests (/science, /metrics, /track).",
        "options": [],
    },
    {
        "id": "silentmessages", "name": "SilentMessageToggle", "default": True,
        "desc": "Send without notifications: start a message with the prefix, or turn on \"always silent\".",
        "options": [
            opt("prefix", "@silent ", "Prefix"),
            opt("always_silent", False, "Always send silently"),
        ],
    },
    {
        "id": "translate", "name": "Translate", "default": False,
        "desc": "Outgoing: \"!tr:de hello\" (or \"!tr hello\" for the default language) is translated before sending. "
                "Incoming (optional): foreign messages get a translation line. Text is sent to the chosen provider.",
        "options": [
            opt("provider", "google", "Provider", "choice", ["google", "deepl", "openai-compatible"],
                help="google: free, no key. deepl: free API key (500k chars/month). "
                     "openai-compatible: Ollama (local, free), Groq, OpenRouter, …"),
            opt("outgoing_prefix", "!tr", "Outgoing prefix"),
            opt("outgoing_default_lang", "en", "Default outgoing language"),
            opt("auto_translate_incoming", False, "Translate incoming foreign messages"),
            opt("incoming_target_lang", "en", "Translate incoming to"),
            opt("incoming_channels", "", "Only these channel IDs (empty = all)"),
            opt("deepl_key", "", "DeepL API key", "secret"),
            opt("openai_base_url", "http://localhost:11434/v1", "OpenAI-compatible base URL"),
            opt("openai_model", "llama3.2", "Model"),
            opt("openai_key", "", "API key (blank for Ollama)", "secret"),
        ],
    },
    {
        "id": "friendssince", "name": "FriendsSince", "default": True,
        "desc": "Adds \"Friends since <date>\" to the bio of friends' profiles.",
        "options": [],
    },
    {
        "id": "pauseinvitesforever", "name": "PauseInvitesForever", "default": False,
        "desc": "When you pause invites on a server you manage, they stay paused until you unpause them "
                "(instead of expiring after at most 24h).",
        "options": [],
    },
]

SCHEMA_BY_ID = {p["id"]: p for p in SCHEMA}


def defaults() -> dict:
    out = {"general": {o["key"]: o["default"] for o in GENERAL["options"]}}
    for p in SCHEMA:
        out[p["id"]] = {"enabled": p["default"], **{o["key"]: o["default"] for o in p["options"]}}
    return out


def load_file() -> dict:
    cfg = defaults()
    try:
        with open(CONFIG_PATH) as f:
            user = json.load(f)
    except (OSError, ValueError):
        user = {}
    for pid, vals in user.items():
        if pid == "vcnarrator" and isinstance(vals, dict) and vals.get("engine") == "espeak-ng":
            vals["engine"] = "system"
        if pid in cfg and isinstance(vals, dict):
            cfg[pid].update({k: v for k, v in vals.items() if k in cfg[pid]})
    return cfg


def save_file(cfg: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    if os.name == "posix":
        os.chmod(tmp, 0o600)  # may hold API keys
    os.replace(tmp, CONFIG_PATH)


class Config:
    """Live view of the config file; re-reads it when it changes on disk."""

    def __init__(self):
        self._mtime = None
        self.data = defaults()
        self.refresh()

    def refresh(self) -> None:
        try:
            m = os.stat(CONFIG_PATH).st_mtime_ns
        except OSError:
            m = None
        if m != self._mtime:
            self._mtime = m
            self.data = load_file()

    def enabled(self, pid: str) -> bool:
        return bool(self.data[pid]["enabled"])

    def section(self, pid: str) -> dict:
        return copy.copy(self.data[pid])
