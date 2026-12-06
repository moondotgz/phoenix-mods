"""
phoenix-mods: Vencord-style plugins for the Discord Phoenix (Rust/GPUI) client, as one mitmproxy addon.

The client is native, so instead of injecting code we rewrite its traffic:
  * gateway websocket (zstd/zlib-stream JSON): decompressed, passed through each enabled plugin,
    recompressed with our own stream per connection;
  * REST requests/responses to discord.com and the attachment CDN.

Config: ~/.config/phoenix-mods/config.json (edited by gui.py), reloaded live.
Never logs message content or tokens.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mitmproxy import http  # noqa: E402

from mods.common import API, GatewayCodec, MessageBody, State, dump, log  # noqa: E402
from mods.config import Config  # noqa: E402
from mods.messagelogger import MessageLogger  # noqa: E402
from mods.outgoing import AnonymiseFileNames, ClearURLs, NoTrack, SilentMessages  # noqa: E402
from mods.relationships import FriendsSince, PauseInvitesForever, RelationshipNotifier  # noqa: E402
from mods.translate import Translate  # noqa: E402
from mods.vcnarrator import VcNarrator  # noqa: E402

# Order matters for outgoing messages: strip prefixes (silent) before translating, clean URLs after.
PLUGINS = [MessageLogger, RelationshipNotifier, VcNarrator, NoTrack, SilentMessages, Translate,
           ClearURLs, AnonymiseFileNames, FriendsSince, PauseInvitesForever]

T_PEEK = re.compile(rb'"t":"([A-Z_]+)"')
SEND = re.compile(API + r"/channels/\d+/messages$")
EDIT = re.compile(API + r"/channels/\d+/messages/\d+$")


def is_gateway(flow: http.HTTPFlow) -> bool:
    host = flow.request.pretty_host
    return host.endswith(".discord.gg") and host.startswith("gateway")


class PhoenixMods:
    def __init__(self):
        self.cfg = Config()
        self.state = State()
        self.plugins = [cls(self) for cls in PLUGINS]
        self.codecs: dict[str, GatewayCodec] = {}

    def active(self):
        return [p for p in self.plugins if self.cfg.enabled(p.id)]

    # ------------------------------------------------------------------ gateway
    def websocket_start(self, flow):
        if is_gateway(flow):
            mode = parse_qs(urlparse(flow.request.url).query).get("compress", [None])[0]
            self.codecs[flow.id] = GatewayCodec(mode)
            self.state.gateway_flow = flow
            log.info(f"gateway connected ({mode or 'uncompressed'})")

    def websocket_end(self, flow):
        self.codecs.pop(flow.id, None)
        if self.state.gateway_flow is flow:
            self.state.gateway_flow = None

    def websocket_message(self, flow):
        codec = self.codecs.get(flow.id)
        if codec is None:
            return
        msgs = flow.websocket.messages
        m = msgs[-1]
        del msgs[:-1]  # don't keep the whole session in memory
        if m.from_client:
            return
        if m.injected:  # raw JSON queued by us/plugins: compress now, in send order
            m.content = codec.encode(m.content)
            return
        try:
            raw = codec.decode(m.content)
        except Exception as e:
            log.error(f"gateway decompress failed ({e}); closing so the client reconnects")
            flow.kill()
            return
        if raw is None:
            m.drop()  # partial zlib payload; emitted once complete
            return
        try:
            outputs = self.dispatch(raw)
        except Exception:
            log.exception("dispatch failed; passing payload through")
            outputs = [raw]
        m.content = codec.encode(outputs[0])
        for extra in outputs[1:]:
            self._inject_raw(flow, extra)

    @staticmethod
    def _inject_raw(flow, data: bytes):
        from mitmproxy import ctx
        ctx.master.commands.call("inject.websocket", flow, True, data, False)

    def dispatch(self, raw: bytes) -> list[bytes]:
        mt = T_PEEK.search(raw[:256])
        if not mt:
            return [raw]
        t = mt.group(1).decode()
        self.cfg.refresh()
        interested = [p for p in self.active() if t in p.events]
        if not interested and t not in State.EVENTS:
            return [raw]
        p = json.loads(raw)
        if p.get("s") is not None:
            self.state.last_seq = p["s"]
        if t in State.EVENTS and isinstance(p.get("d"), dict):
            self.state.update(t, p["d"])
        payloads, changed = [p], False
        for plugin in interested:
            nxt = []
            for x in payloads:
                if x.get("t") not in plugin.events:
                    nxt.append(x)
                    continue
                try:
                    r = plugin.on_dispatch(x)
                except Exception:
                    log.exception(f"{plugin.id}: on_dispatch failed")
                    r = None
                if r is None:
                    nxt.append(x)
                else:
                    nxt.extend(r)
                    changed = True
            payloads = nxt
        if not changed:
            return [raw]
        return [dump(x) for x in payloads] or [raw]

    # ------------------------------------------------------------------ REST
    async def request(self, flow):
        self.cfg.refresh()
        active = self.active()
        for p in active:
            try:
                p.request(flow)
            except Exception:
                log.exception(f"{p.id}: request hook failed")
            if flow.response is not None:
                return
        req = flow.request
        if not req.pretty_host.endswith("discord.com"):
            return
        path = req.path.split("?")[0]
        sending = req.method == "POST" and SEND.match(path)
        editing = req.method == "PATCH" and EDIT.match(path)
        if not (sending or editing):
            return
        msg = MessageBody(flow)
        if editing and msg.content:
            msg.content = self.strip_decorations(msg.content, self.plugins)
        for p in active:
            try:
                p.outgoing_message(msg, flow)
                coro = p.outgoing_message_async(msg, flow)
                if inspect.isawaitable(coro):
                    await coro
            except Exception:
                log.exception(f"{p.id}: outgoing_message failed")
            if flow.response is not None:
                return
        msg.save()

    @staticmethod
    def strip_decorations(content: str, plugins) -> str:
        prefixes = [d for p in plugins for d in p.decorations() if d]
        kept = [l for l in content.split("\n") if not any(l.startswith(d) for d in prefixes)]
        return "\n".join(kept)

    def response(self, flow):
        for p in self.active():
            try:
                p.response(flow)
            except Exception:
                log.exception(f"{p.id}: response hook failed")


addons = [PhoenixMods()]
