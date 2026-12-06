"""Translate: outgoing via prefix, incoming (optional) appended as a line."""

from __future__ import annotations

import asyncio
import json
import re
import urllib.parse
import urllib.request

from mitmproxy import http

from .common import Plugin, dump, ids, log, notify

MARKER = "-# 🌐 "
SAME = "<<SAME>>"
# text worth translating: some letters, not just links / emoji / mentions / code
STRIP_FOR_DETECT = re.compile(r"https?://\S+|<a?:\w+:\d+>|<[@#!&]+\d+>|```.*?```|`[^`]*`|:\w+:", re.S)


class TranslateError(Exception):
    pass


def _http(req: urllib.request.Request, timeout=20) -> bytes:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise TranslateError(f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}")
    except Exception as e:
        raise TranslateError(str(e))


def google(text: str, target: str) -> tuple[str, str | None]:
    data = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": target, "dt": "t", "q": text}).encode()
    req = urllib.request.Request("https://translate.googleapis.com/translate_a/single", data=data,
                                 headers={"User-Agent": "Mozilla/5.0",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    j = json.loads(_http(req))
    out = "".join(seg[0] for seg in j[0] if seg and seg[0])
    return out, j[2] if len(j) > 2 else None


def deepl(text: str, target: str, key: str) -> tuple[str, str | None]:
    if not key:
        raise TranslateError("no DeepL API key set")
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    tl = target.upper()
    tl = {"EN": "EN-US", "PT": "PT-BR"}.get(tl, tl)
    req = urllib.request.Request(f"https://{host}/v2/translate",
                                 data=json.dumps({"text": [text], "target_lang": tl}).encode(),
                                 headers={"Authorization": f"DeepL-Auth-Key {key}",
                                          "Content-Type": "application/json"})
    t = json.loads(_http(req))["translations"][0]
    return t["text"], (t.get("detected_source_language") or "").lower() or None


def openai_compatible(text: str, target: str, base: str, model: str, key: str) -> tuple[str, str | None]:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content":
                f"You are a translation engine. Translate the user's message into the language with code "
                f"'{target}'. Keep Discord markdown, emoji, mentions and links unchanged. Reply with only the "
                f"translation, nothing else. If the message is already in that language, reply exactly {SAME}"},
            {"role": "user", "content": text},
        ],
    }
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers=headers)
    out = json.loads(_http(req, timeout=60))["choices"][0]["message"]["content"].strip()
    return (text, target) if out == SAME else (out, None)


class Translate(Plugin):
    id = "translate"
    events = {"MESSAGE_CREATE"}

    def __init__(self, host):
        super().__init__(host)
        self.inflight = 0

    def decorations(self):
        return [MARKER]

    def translate(self, text: str, target: str) -> tuple[str, str | None]:
        o = self.opts
        if o["provider"] == "deepl":
            return deepl(text, target, o["deepl_key"])
        if o["provider"] == "openai-compatible":
            return openai_compatible(text, target, o["openai_base_url"], o["openai_model"], o["openai_key"])
        return google(text, target)

    # ---- outgoing: "!tr:de text" / "!tr text" ----
    async def outgoing_message_async(self, msg, flow):
        prefix = self.opts["outgoing_prefix"]
        content = msg.content or ""
        if not prefix or not content.startswith(prefix):
            return
        rest = content[len(prefix):]
        m = re.match(r"^:([A-Za-z]{2,3}(?:-[A-Za-z]{2,4})?)\s+", rest)
        if m:
            lang, text = m.group(1), rest[m.end():]
        elif rest[:1].isspace():
            lang, text = self.opts["outgoing_default_lang"], rest.strip()
        else:
            return  # e.g. "!translate" – not ours
        if not text:
            return
        try:
            out, _ = await asyncio.get_running_loop().run_in_executor(None, self.translate, text, lang)
        except TranslateError as e:
            notify("Translation failed", str(e), "error")
            flow.response = http.Response.make(
                400, dump({"message": f"Translation failed: {e}", "code": 50035}),
                {"content-type": "application/json"})
            return
        msg.content = out

    # ---- incoming ----
    def on_dispatch(self, p):
        o = self.opts
        d = p["d"]
        if not o["auto_translate_incoming"]:
            return None
        author = d.get("author") or {}
        if author.get("id") == self.state.self_id or author.get("bot"):
            return None
        chans = ids(o["incoming_channels"])
        if chans and d.get("channel_id") not in chans:
            return None
        text = d.get("content") or ""
        if len(re.sub(r"\W", "", STRIP_FOR_DETECT.sub("", text))) < 4:
            return None
        if self.inflight >= 4:
            return None  # don't pile up requests during a busy burst
        self.inflight += 1
        asyncio.get_running_loop().create_task(self._incoming(dict(d), text, o["incoming_target_lang"]))
        return None

    async def _incoming(self, d: dict, text: str, target: str) -> None:
        try:
            out, src = await asyncio.get_running_loop().run_in_executor(None, self.translate, text, target)
        except TranslateError as e:
            log.info(f"translate: incoming failed: {e}")
            return
        finally:
            self.inflight -= 1
        if (src and src.split("-")[0].lower() == target.split("-")[0].lower()) or \
                _norm(out) == _norm(text) or not out.strip():
            return
        label = f"{MARKER}{src}: " if src else MARKER
        d["content"] = text + "\n" + label + " ".join(out.split())
        self.state.inject({"t": "MESSAGE_UPDATE", "d": d})


def _norm(s: str) -> str:
    return re.sub(r"\W+", "", s).lower()
