"""Shared pieces: gateway codec, client state, plugin base class, request-body helper."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import zlib

try:
    import zstandard
except ImportError as e:  # mitmproxy doesn't always ship it (e.g. uv on Windows)
    raise ImportError("zstandard is missing from mitmproxy's environment. Reinstall with: "
                      "uv tool install mitmproxy --with zstandard --force") from e

from . import config as cfgmod
from . import system

log = logging.getLogger("phoenix-mods")

ZLIB_SUFFIX = b"\x00\x00\xff\xff"
API = r"^/api/v\d+"


def ids(s: str) -> set[str]:
    return {x.strip() for x in str(s).split(",") if x.strip()}


def dump(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode()


def user_name(u: dict | None) -> str | None:
    if not u:
        return None
    return u.get("global_name") or u.get("username")


def notify(title: str, body: str, kind: str = "info") -> None:
    """Desktop notification + entry in the activity log the GUI shows."""
    system.notify(title, body)
    activity(kind, f"{title}: {body}")


def activity(kind: str, text: str) -> None:
    os.makedirs(cfgmod.STATE_DIR, exist_ok=True)
    with open(cfgmod.ACTIVITY_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.time(), "kind": kind, "text": text}, ensure_ascii=False) + "\n")


class GatewayCodec:
    """Per-connection: decompress the server stream, recompress with our own stream."""

    def __init__(self, mode: str | None):
        self.mode = mode
        self.pending = b""
        if mode == "zstd-stream":
            self.dec = zstandard.ZstdDecompressor().decompressobj()
            self.enc = zstandard.ZstdCompressor(level=3).compressobj()
        elif mode == "zlib-stream":
            self.dec = zlib.decompressobj()
            self.enc = zlib.compressobj(6)

    def decode(self, data: bytes) -> bytes | None:
        """A complete JSON payload, or None while more frames are needed."""
        if self.mode is None:
            return data
        if self.mode == "zlib-stream":
            self.pending += data
            if not self.pending.endswith(ZLIB_SUFFIX):
                return None
            data, self.pending = self.pending, b""
            return self.dec.decompress(data)
        out = self.pending + self.dec.decompress(data)
        try:
            json.loads(out)
        except ValueError:
            self.pending = out
            return None
        self.pending = b""
        return out

    def encode(self, payload: bytes) -> bytes:
        if self.mode == "zstd-stream":
            return self.enc.compress(payload) + self.enc.flush(zstandard.COMPRESSOBJ_FLUSH_BLOCK)
        if self.mode == "zlib-stream":
            return self.enc.compress(payload) + self.enc.flush(zlib.Z_SYNC_FLUSH)
        return payload


class State:
    """What we know about the logged-in client, built from gateway traffic."""

    EVENTS = {"READY", "READY_SUPPLEMENTAL", "MESSAGE_CREATE", "GUILD_CREATE", "GUILD_UPDATE",
              "GUILD_DELETE", "CHANNEL_CREATE", "CHANNEL_DELETE", "CHANNEL_UPDATE",
              "RELATIONSHIP_ADD", "RELATIONSHIP_UPDATE", "RELATIONSHIP_REMOVE", "GUILD_MEMBER_UPDATE"}

    def __init__(self):
        self.self_id: str | None = None
        self.users: dict[str, str] = {}          # user id -> display name
        self.guilds: dict[str, dict] = {}        # id -> {"name", "features"}
        self.channels: dict[str, dict] = {}      # id -> {"name", "guild_id", "type"}
        self.relationships: dict[str, dict] = {}  # user id -> {"type", "since", "name"}
        self.gateway_flow = None
        self.gateway_codec: GatewayCodec | None = None
        self.last_seq = None

    # -- helpers --
    def name_of(self, uid: str) -> str:
        return self.users.get(uid) or f"user {uid}"

    def add_user(self, u: dict | None) -> None:
        if u and u.get("id") and user_name(u):
            self.users[u["id"]] = user_name(u)

    def channel_name(self, cid: str) -> str:
        c = self.channels.get(cid)
        return (c or {}).get("name") or f"channel {cid}"

    def _guild(self, g: dict) -> None:
        props = g.get("properties") or {}
        name = props.get("name") or g.get("name")
        feats = props.get("features") or g.get("features") or []
        self.guilds[g["id"]] = {"name": name or f"server {g['id']}", "features": list(feats)}
        for c in g.get("channels") or []:
            self.channels[c["id"]] = {"name": c.get("name"), "guild_id": g["id"], "type": c.get("type")}
        for m in g.get("members") or []:
            self.add_user(m.get("user"))

    def _private(self, c: dict) -> None:
        rec = c.get("recipients") or [{"id": r} for r in c.get("recipient_ids") or []]
        for r in rec:
            if isinstance(r, dict):
                self.add_user(r)
        names = [self.users.get(r["id"] if isinstance(r, dict) else r, "?") for r in rec]
        self.channels[c["id"]] = {"name": c.get("name") or ", ".join(names), "guild_id": None,
                                  "type": c.get("type"),
                                  "recipients": [r["id"] if isinstance(r, dict) else r for r in rec]}

    def _relationship(self, r: dict) -> None:
        uid = r.get("user_id") or (r.get("user") or {}).get("id") or r.get("id")
        self.add_user(r.get("user"))
        self.relationships[uid] = {"type": r.get("type"), "since": r.get("since"),
                                   "name": user_name(r.get("user")) or self.users.get(uid)}

    def update(self, t: str, d: dict) -> None:
        if t == "READY":
            self.self_id = (d.get("user") or {}).get("id")
            self.add_user(d.get("user"))
            for u in d.get("users") or []:
                self.add_user(u)
            for g in d.get("guilds") or []:
                if not g.get("unavailable"):
                    self._guild(g)
            for c in d.get("private_channels") or []:
                self._private(c)
            self.relationships = {}
            for r in d.get("relationships") or []:
                self._relationship(r)
        elif t == "READY_SUPPLEMENTAL":
            for g in d.get("merged_members") or []:
                for m in g:
                    self.add_user(m.get("user"))
        elif t == "MESSAGE_CREATE":
            self.add_user(d.get("author"))
        elif t in ("GUILD_CREATE", "GUILD_UPDATE"):
            if "id" in d and not d.get("unavailable"):
                self._guild(d)
        elif t in ("CHANNEL_CREATE", "CHANNEL_UPDATE"):
            if d.get("guild_id"):
                self.channels[d["id"]] = {"name": d.get("name"), "guild_id": d["guild_id"], "type": d.get("type")}
            else:
                self._private(d)
        elif t in ("RELATIONSHIP_ADD", "RELATIONSHIP_UPDATE"):
            self._relationship(d)
        elif t == "GUILD_MEMBER_UPDATE":
            self.add_user(d.get("user"))

    # -- injection --
    def inject(self, payload: dict) -> bool:
        """Send an extra dispatch to the client. Compressed in send order by the main addon."""
        from mitmproxy import ctx  # noqa: deferred so the GUI never imports mitmproxy
        flow = self.gateway_flow
        if flow is None or flow.websocket is None or flow.websocket.timestamp_end is not None:
            return False
        payload.setdefault("op", 0)
        payload.setdefault("s", self.last_seq)
        ctx.master.commands.call("inject.websocket", flow, True, dump(payload), False)
        return True


class Plugin:
    id = ""
    events: set[str] = set()   # gateway dispatch types this plugin wants

    def __init__(self, host):
        self.host = host

    @property
    def state(self) -> State:
        return self.host.state

    @property
    def opts(self) -> dict:
        return self.host.cfg.data[self.id]

    def decorations(self) -> list[str]:
        """Line prefixes this plugin adds to message content (stripped from your own edits)."""
        return []

    # Hooks (all optional). on_dispatch returns None (unchanged) or a list of payloads.
    def on_dispatch(self, p: dict) -> list[dict] | None: ...
    def request(self, flow) -> None: ...
    def response(self, flow) -> None: ...
    def outgoing_message(self, msg: "MessageBody", flow) -> None: ...
    async def outgoing_message_async(self, msg: "MessageBody", flow) -> None: ...


# ---------------------------------------------------------------------------
# Outgoing message bodies: application/json or multipart/form-data (payload_json + files[n])

class MessageBody:
    def __init__(self, flow):
        self.flow = flow
        ctype = flow.request.headers.get("content-type", "")
        self.multipart = ctype.startswith("multipart/form-data")
        self.parts: list[list] = []
        self.data: dict = {}
        self._payload_idx = None
        if self.multipart:
            m = re.search(r'boundary="?([^";]+)"?', ctype)
            self.boundary = m.group(1).encode()
            self._parse(flow.request.content or b"")
        else:
            try:
                self.data = json.loads(flow.request.content or b"{}")
            except ValueError:
                self.data = {}
        self.original = json.dumps(self.data, sort_keys=True)
        self.files_changed = False

    def _parse(self, body: bytes) -> None:
        delim = b"--" + self.boundary
        for chunk in body.split(delim)[1:]:
            if chunk.startswith(b"--"):
                break
            chunk = chunk[2:] if chunk.startswith(b"\r\n") else chunk
            head, _, content = chunk.partition(b"\r\n\r\n")
            if content.endswith(b"\r\n"):
                content = content[:-2]
            self.parts.append([head, content])
            if b'name="payload_json"' in head:
                self._payload_idx = len(self.parts) - 1
                try:
                    self.data = json.loads(content)
                except ValueError:
                    self.data = {}

    def file_parts(self):
        """Yields (index, filename) of multipart file parts."""
        for i, (head, _) in enumerate(self.parts):
            m = re.search(rb'filename="([^"]*)"', head)
            if m:
                yield i, m.group(1).decode("utf-8", "replace")

    def rename_file_part(self, i: int, new: str) -> None:
        head = self.parts[i][0]
        safe = new.replace('"', "_").encode()
        head = re.sub(rb'filename="[^"]*"', b'filename="' + safe + b'"', head)
        head = re.sub(rb"filename\*=[^;\r\n]*;?", b"", head)
        self.parts[i][0] = head
        self.files_changed = True

    @property
    def content(self) -> str | None:
        return self.data.get("content")

    @content.setter
    def content(self, v: str) -> None:
        self.data["content"] = v

    def save(self) -> None:
        changed = json.dumps(self.data, sort_keys=True) != self.original
        if not changed and not self.files_changed:
            return
        if not self.multipart:
            self.flow.request.content = dump(self.data)
            return
        if self._payload_idx is not None:
            self.parts[self._payload_idx][1] = dump(self.data)
        delim = b"--" + self.boundary
        body = b"".join(delim + b"\r\n" + h + b"\r\n\r\n" + c + b"\r\n" for h, c in self.parts)
        self.flow.request.content = body + delim + b"--\r\n"
