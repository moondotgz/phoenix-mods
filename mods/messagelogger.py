"""MessageLogger: keep deleted messages, show edit history, keep deleted attachments."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
import urllib.request
from collections import OrderedDict

from mitmproxy import http

from . import config as cfgmod
from .common import API, Plugin, ids, log

CACHE_MAX = 50_000
MESSAGES_PATH = re.compile(API + r"/channels/(\d+)/messages(?:\?|$)")
ATTACHMENT_PATH = re.compile(r"^/(?:ephemeral-)?attachments/(\d+)/(\d+)/")
CDN_HOSTS = ("cdn.discordapp.com", "media.discordapp.net")
DELETE_ONE = re.compile(API + r"/channels/\d+/messages/(\d+)$")
DELETE_BULK = re.compile(API + r"/channels/\d+/messages/bulk[-_]delete$")
MY_DELETE_TTL = 120
ATT_DIR = os.path.join(cfgmod.CACHE_DIR, "attachments")


class Store:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS deleted (
                id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL,
                json TEXT NOT NULL, deleted_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS deleted_channel ON deleted(channel_id, id);
            CREATE TABLE IF NOT EXISTS edits (
                message_id INTEGER NOT NULL, content TEXT NOT NULL, replaced_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS edits_msg ON edits(message_id);
            """
        )

    def add_deleted(self, msg: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO deleted VALUES (?,?,?,?)",
                        (int(msg["id"]), int(msg["channel_id"]), json.dumps(msg), time.time()))
        self.db.commit()

    def add_edit(self, mid: str, old: str) -> None:
        self.db.execute("INSERT INTO edits VALUES (?,?,?)", (int(mid), old, time.time()))
        self.db.commit()

    def edits(self, mid: str) -> list[str]:
        return [r[0] for r in self.db.execute(
            "SELECT content FROM edits WHERE message_id=? ORDER BY replaced_at", (int(mid),))]

    def is_deleted(self, mid: str) -> bool:
        return self.db.execute("SELECT 1 FROM deleted WHERE id=?", (int(mid),)).fetchone() is not None

    def deleted_in(self, channel_id: str, lo, hi) -> list[dict]:
        q, args = "SELECT json FROM deleted WHERE channel_id=?", [int(channel_id)]
        if lo is not None:
            q += " AND id>=?"
            args.append(lo)
        if hi is not None:
            q += " AND id<=?"
            args.append(hi)
        return [json.loads(r[0]) for r in self.db.execute(q, args)]

    def deleted_attachment_ids(self) -> set[str]:
        out = set()
        for (j,) in self.db.execute("SELECT json FROM deleted"):
            for a in json.loads(j).get("attachments") or []:
                out.add(str(a.get("id")))
        return out


class AttachmentCache:
    """Disk cache of attachment bodies, keyed by attachment id, LRU by mtime."""

    def __init__(self):
        os.makedirs(ATT_DIR, exist_ok=True)
        self._since_prune = 0

    def path(self, aid: str) -> str:
        return os.path.join(ATT_DIR, aid)

    def has(self, aid: str) -> bool:
        return os.path.exists(self.path(aid))

    def get(self, aid: str) -> tuple[bytes, str] | None:
        p = self.path(aid)
        try:
            with open(p, "rb") as f:
                body = f.read()
            with open(p + ".type") as f:
                ctype = f.read().strip()
            os.utime(p)
            return body, ctype
        except OSError:
            return None

    def put(self, aid: str, body: bytes, ctype: str, limit_mb: int) -> None:
        p = self.path(aid)
        try:
            if os.path.getsize(p) >= len(body):
                os.utime(p)
                return  # keep the biggest variant (original over resized preview)
        except OSError:
            pass
        with open(p + ".tmp", "wb") as f:
            f.write(body)
        os.replace(p + ".tmp", p)
        with open(p + ".type", "w") as f:
            f.write(ctype or "application/octet-stream")
        self._since_prune += len(body)
        if self._since_prune > 32 * 2**20:
            self._since_prune = 0
            self.prune(limit_mb)

    def prune(self, limit_mb: int) -> None:
        files = []
        for name in os.listdir(ATT_DIR):
            if name.isdigit():
                st = os.stat(os.path.join(ATT_DIR, name))
                files.append((st.st_mtime, st.st_size, name))
        total = sum(s for _, s, _ in files)
        for _, size, name in sorted(files):
            if total <= limit_mb * 2**20:
                break
            for suffix in ("", ".type"):
                try:
                    os.remove(os.path.join(ATT_DIR, name + suffix))
                except OSError:
                    pass
            total -= size


class MessageLogger(Plugin):
    id = "messagelogger"
    events = {"MESSAGE_CREATE", "MESSAGE_UPDATE", "MESSAGE_DELETE", "MESSAGE_DELETE_BULK"}

    def __init__(self, host):
        super().__init__(host)
        self.cache: OrderedDict[str, dict] = OrderedDict()
        self.store = Store(os.path.join(cfgmod.DATA_DIR, "messagelogger.sqlite3"))
        self.atts = AttachmentCache()
        self.deleted_atts = self.store.deleted_attachment_ids()
        # Messages this client asked to delete. The client drops those from its list as soon as the
        # request succeeds, so a MESSAGE_UPDATE can't bring them back; we re-create them instead.
        self.my_deletes: dict[str, float] = {}

    def decorations(self):
        return [self.opts["edited_marker"], self.opts["deleted_marker"]]

    # ---- helpers ----
    def remember(self, msg: dict) -> None:
        mid = msg.get("id")
        if not mid or "channel_id" not in msg:
            return
        prev = self.cache.pop(mid, None)
        if prev is not None:
            prev.update(msg)
            msg = prev
        self.cache[mid] = msg
        while len(self.cache) > CACHE_MAX:
            self.cache.popitem(last=False)

    def ignored(self, msg: dict, guild_id=None) -> bool:
        o = self.opts
        author = msg.get("author") or {}
        if o["ignore_self"] and self.state.self_id and author.get("id") == self.state.self_id:
            return True
        if o["ignore_bots"] and author.get("bot"):
            return True
        if author.get("id") in ids(o["ignore_users"]):
            return True
        if str(msg.get("channel_id")) in ids(o["ignore_channels"]):
            return True
        gid = guild_id or msg.get("guild_id") or (self.state.channels.get(str(msg.get("channel_id"))) or {}).get("guild_id")
        return bool(gid) and str(gid) in ids(o["ignore_guilds"])

    def decorate(self, msg: dict, deleted: bool, history=None) -> dict:
        out = dict(msg)
        lines = [msg.get("content") or ""]
        if history and self.opts["log_edits"]:
            lines += [self.opts["edited_marker"] + _one_line(h) for h in history]
        if deleted:
            lines.append(self.opts["deleted_marker"])
        out["content"] = "\n".join(l for l in lines if l)
        return out

    # ---- gateway ----
    def on_dispatch(self, p):
        t, d = p["t"], p["d"]
        if t == "MESSAGE_CREATE":
            self.remember(d)
        elif t == "MESSAGE_UPDATE":
            return self.on_update(p)
        elif t == "MESSAGE_DELETE" and self.opts["log_deletes"]:
            return self.on_delete(p, [d["id"]])
        elif t == "MESSAGE_DELETE_BULK" and self.opts["log_deletes"]:
            return self.on_delete(p, list(d.get("ids", [])))
        return None

    def on_update(self, p):
        d = p["d"]
        mid = d.get("id")
        old = self.cache.get(mid)
        old_content = old.get("content") if old is not None else None  # before remember() mutates it
        self.remember(d)
        cur = self.cache.get(mid, d)
        if old is None or "content" not in d or self.ignored(cur) or self.store.is_deleted(mid):
            return None
        if old_content and d["content"] != old_content:
            self.store.add_edit(mid, old_content)
        history = self.store.edits(mid)
        if not history:
            return None
        return [{**p, "d": self.decorate(d, deleted=False, history=history)}]

    def on_delete(self, p, mids):
        d = p["d"]
        gid = d.get("guild_id")
        out, passthrough = [], []
        for mid in mids:
            msg = self.cache.get(mid)
            if msg is None or self.ignored(msg, gid):
                passthrough.append(mid)
                continue
            msg = dict(msg)
            if gid:
                msg.setdefault("guild_id", gid)
            self.store.add_deleted(msg)
            if self.opts["log_deleted_attachments"]:
                self.keep_attachments(msg)
            shown = self.decorate(msg, deleted=True, history=self.store.edits(mid))
            if self.my_deletes.pop(mid, None) is not None:
                # never re-ping anyone for a message coming back
                shown.update(mentions=[], mention_roles=[], mention_everyone=False)
                out.append({"op": 0, "s": p.get("s"), "t": "MESSAGE_CREATE", "d": shown})
            else:
                out.append({"op": 0, "s": p.get("s"), "t": "MESSAGE_UPDATE", "d": shown})
        if not out:
            return None
        if passthrough:
            out.append(p if p["t"] == "MESSAGE_DELETE" else {**p, "d": {**d, "ids": passthrough}})
        log.info(f"messagelogger: kept {len(mids) - len(passthrough)} deleted message(s)")
        return out

    # ---- attachments ----
    def keep_attachments(self, msg: dict) -> None:
        for a in msg.get("attachments") or []:
            aid = str(a.get("id"))
            self.deleted_atts.add(aid)
            if not self.atts.has(aid) and a.get("size", 0) < 100 * 2**20:
                asyncio.get_running_loop().run_in_executor(None, self._download, aid, a)

    def _download(self, aid: str, a: dict) -> None:
        for url in (a.get("url"), a.get("proxy_url")):
            if not url:
                continue
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    self.atts.put(aid, r.read(), r.headers.get("content-type", ""),
                                  self.opts["attachment_cache_mb"])
                    return
            except Exception as e:  # deleted already, expired, …
                log.info(f"messagelogger: couldn't fetch deleted attachment {aid}: {e}")

    def request(self, flow):
        req = flow.request
        if req.pretty_host.endswith("discord.com"):
            self._note_my_delete(req)
            return
        if req.pretty_host not in CDN_HOSTS or not self.opts["log_deleted_attachments"]:
            return
        m = ATTACHMENT_PATH.match(flow.request.path)
        if m and m.group(2) in self.deleted_atts:
            hit = self.atts.get(m.group(2))
            if hit:
                flow.response = http.Response.make(200, hit[0], {"content-type": hit[1],
                                                                 "cache-control": "max-age=86400"})

    def _note_my_delete(self, req) -> None:
        path = req.path.split("?")[0]
        mids = []
        if req.method == "DELETE" and (m := DELETE_ONE.match(path)):
            mids = [m.group(1)]
        elif req.method == "POST" and DELETE_BULK.match(path):
            try:
                mids = [str(x) for x in json.loads(req.content or b"{}").get("messages", [])]
            except ValueError:
                pass
        if mids:
            now = time.time()
            self.my_deletes = {k: t for k, t in self.my_deletes.items() if now - t < MY_DELETE_TTL}
            self.my_deletes.update({mid: now for mid in mids})

    def response(self, flow):
        req = flow.request
        if req.pretty_host in CDN_HOSTS:
            self.cache_attachment(flow)
            return
        if req.method != "GET" or not req.pretty_host.endswith("discord.com"):
            return
        mt = MESSAGES_PATH.match(req.path)
        if not mt or flow.response is None or flow.response.status_code != 200:
            return
        try:
            page = flow.response.json()
        except ValueError:
            return
        if isinstance(page, list):
            flow.response.text = json.dumps(self.patch_page(mt.group(1), req, page),
                                            ensure_ascii=False, separators=(",", ":"))

    def cache_attachment(self, flow):
        if not self.opts["log_deleted_attachments"] or flow.response is None:
            return
        if flow.response.status_code != 200 or "range" in flow.request.headers:
            return
        m = ATTACHMENT_PATH.match(flow.request.path)
        body = flow.response.raw_content and flow.response.content
        if m and body:
            self.atts.put(m.group(2), body, flow.response.headers.get("content-type", ""),
                          self.opts["attachment_cache_mb"])

    def patch_page(self, channel_id, req, page):
        for msg in page:
            self.remember(msg)
        q = req.query
        limit = int(q.get("limit", "50") or 50)
        msg_ids = [int(m["id"]) for m in page if "id" in m]
        cursor = any(k in q for k in ("before", "around", "after"))
        if msg_ids:
            lo, hi = min(msg_ids), max(msg_ids)
            if not cursor:
                hi = None
            if len(page) < limit and "after" not in q:
                lo = None
        elif cursor:
            return page
        else:
            lo = hi = None
        present = {str(i) for i in msg_ids}
        out = []
        for msg in page:
            if not self.ignored(msg):
                hist = self.store.edits(msg["id"])
                if hist:
                    msg = self.decorate(msg, deleted=False, history=hist)
            out.append(msg)
        if self.opts["log_deletes"]:
            for msg in self.store.deleted_in(channel_id, lo, hi):
                if msg["id"] not in present and not self.ignored(msg):
                    out.append(self.decorate(msg, deleted=True, history=self.store.edits(msg["id"])))
        out.sort(key=lambda m: int(m["id"]), reverse=True)
        return out


def _one_line(s: str) -> str:
    s = " ".join(s.split())
    return s if len(s) <= 300 else s[:297] + "…"
