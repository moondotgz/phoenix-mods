"""Small request-side plugins: ClearURLs, AnonymiseFileNames, NoTrack, SilentMessageToggle."""

from __future__ import annotations

import json
import os
import random
import re
import string
import time
from collections import OrderedDict
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from mitmproxy import http

from .common import API, MessageBody, Plugin, dump, log

# ---------------------------------------------------------------------------- ClearURLs

GLOBAL_PARAMS = re.compile(
    r"^(utm_\w+|fbclid|gclid|gclsrc|dclid|gbraid|wbraid|msclkid|yclid|twclid|ttclid|li_fat_id|"
    r"mc_cid|mc_eid|_hsenc|_hsmi|__hssc|__hstc|__hsfp|hsCtaTracking|mkt_tok|_ga|_gl|_ke|"
    r"wt_mc|wt_zmc|trk|trkCampaign|trkInfo|sc_cid|oly_anon_id|oly_enc_id|vero_id|vero_conv|"
    r"rb_clickid|s_cid|ncid|cmpid|ito|spm|scm|epik|igshid|igsh|ref_src|ref_url|share_id|"
    r"tracking_source|at_medium|at_campaign|ss_source|ss_campaign_id|zanpid|irclickid|"
    r"cvid|ocid|_branch_match_id|_branch_referrer)$",
    re.I,
)
DOMAIN_PARAMS = [
    (re.compile(r"(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$"), re.compile(r"^(si|feature|pp|ab_channel|embeds_\w+)$")),
    (re.compile(r"(^|\.)(spotify\.com|spotify\.link)$"), re.compile(r"^(si|context|utm_\w+|nd|dlsi)$")),
    (re.compile(r"(^|\.)(twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com)$"), re.compile(r"^(s|t|ref_src|ref_url|cxt)$")),
    (re.compile(r"(^|\.)(instagram\.com)$"), re.compile(r"^(igsh|igshid|img_index)$")),
    (re.compile(r"(^|\.)(tiktok\.com)$"), re.compile(r"^(_r|_t|is_from_webapp|sender_device|share_\w+|tt_\w+|u_code|preview_pb|language|timestamp|user_id|sec_user_id|social_share_type|source|checksum|enter_from|web_id|refer|embed_source|referer_url|referer_video_id|q|lang)$")),
    (re.compile(r"(^|\.)(reddit\.com|redd\.it)$"), re.compile(r"^(share_id|rdt|context|ref|ref_source|ref_campaign|correlation_id|post_fullname|post_index|\$deep_link|\$3p|\$original_url|_branch_\w+)$")),
    (re.compile(r"(^|\.)amazon\.[a-z.]+$"), re.compile(r"^(pd_rd_\w+|pf_rd_\w+|_encoding|psc|ref_?|qid|sr|keywords|crid|sprefix|dib|dib_tag|content-id|linkCode|linkId|th|camp|creative|creativeASIN|ascsubtag|smid)$")),
    (re.compile(r"(^|\.)(facebook\.com|fb\.watch)$"), re.compile(r"^(mibextid|rdid|share_url|__cft__\[0\]|__tn__|refsrc|hrc|_rdr)$")),
    (re.compile(r"(^|\.)(linkedin\.com)$"), re.compile(r"^(rcm|trackingId|refId|lipi|midToken|midSig|trk\w*|originalSubdomain)$")),
    (re.compile(r"(^|\.)(google\.[a-z.]+)$"), re.compile(r"^(ved|ei|sei|gs_lcp|gs_lp|sclient|oq|aqs|sourceid|uact|bih|biw|sa|usg|rlz|sxsrf|iflsig|gs_ssp|client|sca_esv|sca_upv|dpr)$")),
    (re.compile(r"(^|\.)(aliexpress\.[a-z.]+)$"), re.compile(r"^(spm|scm|aff_\w+|algo_\w+|sk|pdp_\w+|gps-id|btsid|ws_ab_test|af|cv|cn|dp|utparam|srcSns|businessType|social_params|platform|tt|_t|curPageLogUid)$")),
]
URL_RE = re.compile(r"https?://[^\s<>()\[\]`'\"]+[^\s<>()\[\]`'\".,;:!?]")


def clean_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower()
    domain_rule = next((p for d, p in DOMAIN_PARAMS if d.search(host)), None)
    path = parts.path
    if domain_rule is not None and "amazon." in host:
        path = re.sub(r"/ref=[^/?]*", "", path)
    if not parts.query and path == parts.path:
        return url
    keep = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not GLOBAL_PARAMS.match(k) and not (domain_rule and domain_rule.match(k))]
    query = urlencode(keep, doseq=True, safe="/:@,") if keep != parse_qsl(parts.query, keep_blank_values=True) else parts.query
    return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))


def clean_text(text: str) -> str:
    out, last = [], 0
    for m in URL_RE.finditer(text):
        if text.count("`", 0, m.start()) % 2:  # inside inline code
            continue
        out.append(text[last:m.start()])
        out.append(clean_url(m.group(0)))
        last = m.end()
    out.append(text[last:])
    return "".join(out)


class ClearURLs(Plugin):
    id = "clearurls"

    def outgoing_message(self, msg, flow):
        if msg.content:
            msg.content = clean_text(msg.content)


# ---------------------------------------------------------------------------- AnonymiseFileNames

ATTACHMENTS_PATH = re.compile(API + r"/channels/\d+/attachments$")


class AnonymiseFileNames(Plugin):
    id = "anonymisefilenames"

    def __init__(self, host):
        super().__init__(host)
        self.renamed: OrderedDict[str, str] = OrderedDict()  # original -> anon, for this upload session

    def anon(self, name: str) -> str:
        if name in self.renamed.values():
            return name
        if name in self.renamed:
            return self.renamed[name]
        base, ext = os.path.splitext(name)
        if ext.lower() in (".gz", ".bz2", ".xz", ".zst") and os.path.splitext(base)[1]:
            ext = os.path.splitext(base)[1] + ext
        o = self.opts
        if o["method"] == "consistent":
            new = o["consistent_name"] or "file"
        elif o["method"] == "timestamp":
            new = str(int(time.time() * 1000))
        else:
            new = "".join(random.choices(string.ascii_letters + string.digits, k=max(1, int(o["random_length"]))))
        new += ext
        self.renamed[name] = new
        while len(self.renamed) > 200:
            self.renamed.popitem(last=False)
        return new

    def request(self, flow):
        # two-step uploads: POST /channels/:id/attachments {"files":[{"filename": ...}]}
        req = flow.request
        if req.method == "POST" and req.pretty_host.endswith("discord.com") and ATTACHMENTS_PATH.match(req.path):
            try:
                data = json.loads(req.content)
            except ValueError:
                return
            for f in data.get("files") or []:
                if f.get("filename") and not _spoiler(f["filename"]):
                    f["filename"] = self.anon(f["filename"])
                elif f.get("filename"):
                    f["filename"] = "SPOILER_" + self.anon(f["filename"][8:])
            req.content = dump(data)

    def outgoing_message(self, msg, flow):
        for a in msg.data.get("attachments") or []:
            if a.get("filename"):
                n = a["filename"]
                a["filename"] = "SPOILER_" + self.anon(n[8:]) if _spoiler(n) else self.anon(n)
        for i, name in list(msg.file_parts()):
            msg.rename_file_part(i, "SPOILER_" + self.anon(name[8:]) if _spoiler(name) else self.anon(name))


def _spoiler(name: str) -> bool:
    return name.startswith("SPOILER_")


# ---------------------------------------------------------------------------- NoTrack

TRACKING = re.compile(API + r"/(science|metrics(/v\d+)?|track)(/|\?|$)")


class NoTrack(Plugin):
    id = "notrack"

    def __init__(self, host):
        super().__init__(host)
        self.blocked = 0

    def request(self, flow):
        req = flow.request
        if req.pretty_host.endswith("discord.com") and (TRACKING.match(req.path) or req.path.startswith("/error-reporting-proxy/")):
            flow.response = http.Response.make(204)
            self.blocked += 1
            if self.blocked in (1, 10, 100) or self.blocked % 1000 == 0:
                log.info(f"notrack: blocked {self.blocked} tracking request(s)")


# ---------------------------------------------------------------------------- SilentMessageToggle

SUPPRESS_NOTIFICATIONS = 1 << 12


class SilentMessages(Plugin):
    id = "silentmessages"

    def outgoing_message(self, msg, flow):
        if flow.request.method != "POST":
            return  # edits can't change flags
        prefix = self.opts["prefix"]
        content = msg.content or ""
        silent = self.opts["always_silent"]
        if prefix and content.startswith(prefix):
            msg.content = content[len(prefix):]
            silent = True
        elif prefix.strip() and content.strip() == prefix.strip():
            return
        if silent:
            msg.data["flags"] = int(msg.data.get("flags") or 0) | SUPPRESS_NOTIFICATIONS
