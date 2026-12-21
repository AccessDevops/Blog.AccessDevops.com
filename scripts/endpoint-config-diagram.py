#!/usr/bin/env python3
"""Generate public/diagrams/r2-and-b2-client-config.svg.

One signed request, the two places a region string is written, and what six
endpoints answered when asked with a key that authenticates nothing.

All six answers were measured on 21 December 2026 with
scripts/endpoint-probe.py (results reproduced in the article's table).
"""
from pathlib import Path

W, H = 940, 640
INK, ACCENT, MUTED, RULE, CARD, MUTED_BG = (
    "#020817", "#2563EB", "#64748B", "#E2E8F0", "#FFFFFF", "#F8FAFC",
)
SANS = "Inter, system-ui, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, monospace"

out = []
add = out.append


def text(x, y, s, size=11.5, fill=INK, weight=400, family=SANS, anchor="start"):
    add(f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>')


def box(x, y, w, h, stroke=RULE, fill=CARD, r=8):
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="1"/>')


def arrow(x1, y1, x2, y2):
    add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{MUTED}" stroke-width="1"/>')
    add(f'<path d="M{x2 - 8} {y2 - 4} L{x2} {y2} L{x2 - 8} {y2 + 4}" fill="none" '
        f'stroke="{MUTED}" stroke-width="1"/>')


add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
    f'role="img" aria-labelledby="t">')
add('<title id="t">A SigV4 request names its region twice, in the hostname and in the credential '
    'scope. Six endpoints asked with a key that authenticates nothing: three 400s that name the '
    'expected region, three 403s that name the key or the signature.</title>')
add(f'<rect width="{W}" height="{H}" fill="{CARD}"/>')

text(40, 44, "The region string is written twice in one request", 15.5, INK, 600)
text(40, 64, "The hostname picks the endpoint that answers; the credential scope carries the region "
             "the signature was computed for.", 11.5, MUTED)

# --- the request ------------------------------------------------------------
box(40, 86, 500, 138, RULE, MUTED_BG)
lx = 56
text(lx, 112, "GET / HTTP/1.1", 11, INK, 400, MONO)
text(lx, 133, "Host: s3.us-west-004.backblazeb2.com", 11, INK, 400, MONO)
add(f'<line x1="{lx}" y1="139" x2="{lx + 244}" y2="139" stroke="{ACCENT}" stroke-width="1"/>')
text(lx, 157, "x-amz-date: 20261221T101500Z", 11, MUTED, 400, MONO)
text(lx, 178, "Authorization: AWS4-HMAC-SHA256", 11, MUTED, 400, MONO)
text(lx, 196, "  Credential=004dead…/20261221/us-east-1/s3/aws4_request", 11, MUTED, 400, MONO)
add(f'<line x1="{lx + 224}" y1="202" x2="{lx + 272}" y2="202" stroke="{ACCENT}" stroke-width="1"/>')
text(lx, 214, "  Signature=9f2c1ae4…", 11, MUTED, 400, MONO)

# --- the two callouts -------------------------------------------------------
box(560, 86, 340, 62)
text(574, 106, "1 · HOSTNAME", 10, ACCENT, 600, MONO)
text(574, 124, "s3.us-west-004.backblazeb2.com is the", 11.5, INK)
text(574, 140, "cluster that answers. B2 pins one per account.", 11.5, MUTED)

box(560, 160, 340, 62)
text(574, 180, "2 · CREDENTIAL SCOPE", 10, ACCENT, 600, MONO)
text(574, 198, "us-east-1 is the region the signature was", 11.5, INK)
text(574, 214, "computed for. The server checks it separately.", 11.5, MUTED)

arrow(540, 128, 558, 118)
arrow(540, 190, 558, 190)

# --- the measured answers ---------------------------------------------------
add(f'<line x1="40" y1="252" x2="900" y2="252" stroke="{RULE}" stroke-width="1"/>')
text(40, 274, "one signed request each, no valid credentials, 21 December 2026", 10.5, MUTED, 400, MONO)
text(40, 302, "endpoint", 10.5, MUTED, 400, MONO)
text(340, 302, "region sent", 10.5, MUTED, 400, MONO)
text(480, 302, "what came back", 10.5, MUTED, 400, MONO)

rows = [
    ("s3.eu-west-3.amazonaws.com", "us-east-1", "400 AuthorizationHeaderMalformed → 'eu-west-3'"),
    ("s3.eu-central-1.wasabisys.com", "auto", "400 AuthorizationHeaderMalformed → its region"),
    ("s3.gra.io.cloud.ovh.net", "auto", "400 AuthorizationHeaderMalformed → 'gra'"),
    ("s3.us-west-004.backblazeb2.com", "any of three", "403 InvalidAccessKeyId → the key only"),
    ("nyc3.digitaloceanspaces.com", "any of three", "403 InvalidAccessKeyId → the key only"),
    ("storage.googleapis.com", "any of three", "403 SignatureDoesNotMatch → 'Access denied.'"),
]
y = 330
for endpoint, region, answer in rows:
    text(40, y, endpoint, 11, INK, 400, MONO)
    text(340, y, region, 11, MUTED, 400, MONO)
    text(480, y, answer, 11, INK, 400, MONO)
    y += 30

add(f'<line x1="40" y1="520" x2="900" y2="520" stroke="{RULE}" stroke-width="1"/>')
text(40, 544, "Three endpoints answered 400 and spelled out the region they serve. Three answered 403 "
              "and pointed at the key", 11.5, MUTED)
text(40, 562, "or the signature instead — the wrong region never appears in the message you have to "
              "read.", 11.5, MUTED)
text(40, 586, "Wasabi and OVHcloud name the region only for a value they do not recognise: the same "
              "request signed for us-east-1", 11.5, MUTED)
text(40, 604, "passes their region check and fails later, at the key.", 11.5, MUTED)
text(40, 628, "Measured with scripts/endpoint-probe.py — 25-character key of the right shape, "
              "signature computed, nothing stored.", 10.5, MUTED)

add("</svg>")

Path(__file__).resolve().parent.parent.joinpath(
    "public/diagrams/r2-and-b2-client-config.svg"
).write_text("\n".join(out) + "\n", encoding="utf-8")
print("written")
