"""RelationshipNotifier + FriendsSince + PauseInvitesForever (all need the relationship/guild state)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.request
from datetime import datetime

from . import config as cfgmod
from .common import API, Plugin, log, notify

FRIEND, BLOCKED, INCOMING, OUTGOING = 1, 2, 3, 4
GROUP_DM = 3
SELF_ACTION_TTL = 60


class RelationshipNotifier(Plugin):
    id = "relationshipnotifier"
    events = {"READY", "RELATIONSHIP_ADD", "RELATIONSHIP_UPDATE", "RELATIONSHIP_REMOVE",
              "GUILD_CREATE", "GUILD_DELETE", "CHANNEL_CREATE", "CHANNEL_DELETE", "CHANNEL_RECIPIENT_REMOVE"}

    def __init__(self, host):
        super().__init__(host)
        self.self_actions: dict[str, float] = {}  # "kind:id" -> time the client asked for it
        self.snap = {"friends": {}, "requests": {}, "guilds": {}, "groups": {}}

    # ---- snapshot (for offline removals) ----
    def _snap_path(self) -> str:
        return os.path.join(cfgmod.DATA_DIR, f"relationships-{self.state.self_id}.json")

    def _current(self) -> dict:
        st = self.state
        return {
            "friends": {u: r.get("name") or st.name_of(u) for u, r in st.relationships.items() if r["type"] == FRIEND},
            "requests": {u: r.get("name") or st.name_of(u) for u, r in st.relationships.items() if r["type"] == INCOMING},
            "guilds": {g: v["name"] for g, v in st.guilds.items()},
            "groups": {c: v["name"] for c, v in st.channels.items() if v.get("type") == GROUP_DM},
        }

    def _save(self) -> None:
        if not self.state.self_id:
            return
        self.snap = self._current()
        os.makedirs(cfgmod.DATA_DIR, exist_ok=True)
        with open(self._snap_path() + ".tmp", "w") as f:
            json.dump(self.snap, f, ensure_ascii=False)
        os.replace(self._snap_path() + ".tmp", self._snap_path())

    def _offline_check(self, ready: dict) -> None:
        try:
            with open(self._snap_path()) as f:
                old = json.load(f)
        except (OSError, ValueError):
            return
        cur = self._current()
        o = self.opts
        unavailable = {g["id"] for g in ready.get("guilds") or [] if g.get("unavailable")}
        gone = lambda k: {i: n for i, n in old.get(k, {}).items() if i not in cur[k]}
        if o["friends"]:
            for uid, name in gone("friends").items():
                if self.state.relationships.get(uid, {}).get("type") != BLOCKED:
                    notify("Friend removed (while offline)", f"{name} is no longer your friend", "relationship")
        if o["friend_request_cancels"]:
            for uid, name in gone("requests").items():
                if self.state.relationships.get(uid, {}).get("type") != FRIEND:
                    notify("Friend request cancelled (while offline)", f"{name} cancelled their request", "relationship")
        if o["servers"]:
            for gid, name in gone("guilds").items():
                if gid not in unavailable:
                    notify("Removed from server (while offline)", f"You're no longer in {name}", "relationship")
        if o["groups"]:
            for cid, name in gone("groups").items():
                notify("Removed from group (while offline)", f"You're no longer in the group {name}", "relationship")

    # ---- self actions (so we don't notify about things you did) ----
    def _mark(self, key: str) -> None:
        now = time.time()
        self.self_actions = {k: t for k, t in self.self_actions.items() if now - t < SELF_ACTION_TTL}
        self.self_actions[key] = now

    def _by_me(self, key: str) -> bool:
        return time.time() - self.self_actions.get(key, 0) < SELF_ACTION_TTL

    def request(self, flow):
        req = flow.request
        if not req.pretty_host.endswith("discord.com") or req.method not in ("DELETE", "PUT", "POST"):
            return
        p = req.path.split("?")[0]
        if m := re.match(API + r"/users/@me/relationships/(\d+)$", p):
            self._mark(f"rel:{m.group(1)}")
        elif m := re.match(API + r"/users/@me/guilds/(\d+)$", p):
            self._mark(f"guild:{m.group(1)}")
        elif m := re.match(API + r"/guilds/(\d+)(/delete)?$", p):
            if req.method == "DELETE" or m.group(2):
                self._mark(f"guild:{m.group(1)}")
        elif m := re.match(API + r"/channels/(\d+)$", p):
            if req.method == "DELETE":
                self._mark(f"chan:{m.group(1)}")
        elif m := re.match(API + r"/channels/(\d+)/recipients/(\d+)$", p):
            self._mark(f"chan:{m.group(1)}")

    # ---- gateway ----
    def on_dispatch(self, p):
        t, d = p["t"], p["d"] or {}
        o = self.opts
        st = self.state
        if t == "READY":
            if o["offline_removals"]:
                self._offline_check(d)
            self._save()
            return None
        if t == "RELATIONSHIP_REMOVE":
            uid = d.get("id") or d.get("user_id")
            prev = self.snap["friends"].get(uid) or self.snap["requests"].get(uid)
            rtype = d.get("type")
            if rtype is None:
                rtype = FRIEND if uid in self.snap["friends"] else INCOMING if uid in self.snap["requests"] else None
            name = prev or st.name_of(uid)
            if not self._by_me(f"rel:{uid}"):
                if rtype == FRIEND and o["friends"]:
                    notify("Friend removed", f"{name} removed you as a friend", "relationship")
                elif rtype == INCOMING and o["friend_request_cancels"]:
                    notify("Friend request cancelled", f"{name} cancelled their friend request", "relationship")
            st.relationships.pop(uid, None)
        elif t == "GUILD_DELETE":
            gid = d.get("id")
            if not d.get("unavailable"):
                name = self.snap["guilds"].get(gid) or (st.guilds.get(gid) or {}).get("name") or f"server {gid}"
                if not self._by_me(f"guild:{gid}") and o["servers"]:
                    notify("Removed from server", f"You were removed from {name} (kicked, banned or it was deleted)",
                           "relationship")
                st.guilds.pop(gid, None)
        elif t == "CHANNEL_DELETE" and d.get("type") == GROUP_DM:
            cid = d.get("id")
            name = self.snap["groups"].get(cid) or st.channel_name(cid)
            if not self._by_me(f"chan:{cid}") and o["groups"]:
                notify("Removed from group", f"You were removed from the group {name}", "relationship")
            st.channels.pop(cid, None)
        elif t == "CHANNEL_RECIPIENT_REMOVE":
            cid = d.get("channel_id")
            if (d.get("user") or {}).get("id") == st.self_id and not self._by_me(f"chan:{cid}") and o["groups"]:
                notify("Removed from group", f"You were removed from the group {st.channel_name(cid)}", "relationship")
        self._save()
        return None


class FriendsSince(Plugin):
    id = "friendssince"
    PROFILE = re.compile(API + r"/users/(\d+)/profile")

    def response(self, flow):
        req = flow.request
        if req.method != "GET" or not req.pretty_host.endswith("discord.com"):
            return
        m = self.PROFILE.match(req.path)
        if not m or flow.response is None or flow.response.status_code != 200:
            return
        rel = self.state.relationships.get(m.group(1))
        if not rel or rel.get("type") != FRIEND or not rel.get("since"):
            return
        try:
            since = datetime.fromisoformat(rel["since"].replace("Z", "+00:00"))
            data = flow.response.json()
        except ValueError:
            return
        line = f"-# 🤝 Friends since {since.strftime('%b %-d, %Y')}"
        prof = data.setdefault("user_profile", {})
        bio = prof.get("bio") or ""
        prof["bio"] = f"{bio}\n\n{line}" if bio else line
        flow.response.text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class PauseInvitesForever(Plugin):
    id = "pauseinvitesforever"
    INCIDENT = re.compile(API + r"/guilds/(\d+)/incident-actions$")

    def response(self, flow):
        req = flow.request
        m = self.INCIDENT.match(req.path.split("?")[0])
        if not m or req.method != "PUT" or not req.pretty_host.endswith("discord.com"):
            return
        if flow.response is None or flow.response.status_code >= 300:
            return
        try:
            body = json.loads(req.content or b"{}")
        except ValueError:
            return
        if "invites_disabled_until" not in body:
            return
        gid = m.group(1)
        feats = list((self.state.guilds.get(gid) or {}).get("features") or [])
        pausing = body["invites_disabled_until"] is not None
        if pausing == ("INVITES_DISABLED" in feats):
            return
        feats = feats + ["INVITES_DISABLED"] if pausing else [f for f in feats if f != "INVITES_DISABLED"]
        headers = {k: v for k, v in req.headers.items()
                   if k.lower() in ("authorization", "user-agent", "x-super-properties", "x-discord-locale",
                                    "x-discord-timezone", "accept-language")}
        headers["content-type"] = "application/json"
        url = f"https://{req.pretty_host}{req.path.split('/guilds/')[0]}/guilds/{gid}"
        asyncio.get_running_loop().run_in_executor(None, self._patch, url, headers, feats, gid, pausing)

    def _patch(self, url, headers, feats, gid, pausing):
        try:
            r = urllib.request.Request(url, method="PATCH", headers=headers,
                                       data=json.dumps({"features": feats}).encode())
            urllib.request.urlopen(r, timeout=15).close()
            name = (self.state.guilds.get(gid) or {}).get("name", gid)
            notify("Invites " + ("paused indefinitely" if pausing else "resumed"), name, "info")
        except Exception as e:
            log.warning(f"pauseinvitesforever: PATCH failed: {e}")
            notify("PauseInvitesForever failed", str(e), "error")
