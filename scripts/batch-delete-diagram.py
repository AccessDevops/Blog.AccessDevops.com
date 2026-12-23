#!/usr/bin/env python3
"""Emit public/diagrams/batch-delete-versions-at-scale.svg.

Flat fills, one accent, 1px rules, no external fonts. Body text is 11.5 px, so keep
every line under ~40 characters inside a 250 px panel.
"""
from pathlib import Path

W, H = 940, 560
C = {
    "ink": "#020817",
    "accent": "#2563EB",
    "muted": "#64748B",
    "rule": "#E2E8F0",
    "card": "#FFFFFF",
    "soft": "#F8FAFC",
}
SANS = "Inter, system-ui, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, monospace"

out: list[str] = []


def text(x, y, s, size=11.5, fill=None, family=SANS, weight="400", anchor="start"):
    fill = fill or C["ink"]
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out.append(
        f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>'
    )


def rect(x, y, w, h, stroke=None, fill="none", rx=6, sw=1):
    stroke = stroke or C["rule"]
    out.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{sw}"/>'
    )


def line(x1, y1, x2, y2, stroke=None, sw=1):
    out.append(
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke or C["rule"]}" '
        f'stroke-width="{sw}"/>'
    )


def arrow(x1, y1, x2, y2):
    line(x1, y1, x2 - 7, y2, stroke=C["muted"])
    out.append(
        f'<path d="M{x2 - 8} {y2 - 4} L{x2} {y2} L{x2 - 8} {y2 + 4}" fill="none" '
        f'stroke="{C["muted"]}" stroke-width="1"/>'
    )


# ---- header -----------------------------------------------------------------
text(40, 46, "Deleting every version: which request frees the bytes", size=15.5, weight="600")
text(40, 66, "A versioned key keeps its history in separate versions. Only a delete that names the version removes one.",
     size=11.5, fill=C["muted"])

# ---- three panels -----------------------------------------------------------
PT, PB = 92, 306
for x, w, label in ((40, 250, "the bucket · versioned"), (330, 270, "the listing"), (650, 250, "the delete")):
    rect(x, PT, w, PB - PT, fill=C["soft"], rx=8)
    text(x + 14, PT + 20, label, size=10.5, fill=C["muted"], family=MONO)

# panel A — three versions of one key
rect(56, 128, 218, 44, fill=C["card"])
text(68, 148, "v3 · current", size=12, weight="600")
text(68, 164, "logs/000123.bin · 2 KiB", size=10.5, fill=C["muted"], family=MONO)
rect(56, 178, 218, 44, fill=C["card"])
text(68, 198, "v2 · noncurrent", size=12, weight="600")
text(68, 214, "5 MiB · billed every month", size=10.5, fill=C["muted"], family=MONO)
rect(56, 228, 218, 44, fill=C["card"])
text(68, 248, "v1 · noncurrent", size=12, weight="600")
text(68, 264, "5 MiB · billed every month", size=10.5, fill=C["muted"], family=MONO)
text(56, 296, "A plain DELETE adds a marker above", size=11, fill=C["muted"])

# panel B — the listing that produces the manifest
text(344, 132, "ListObjectVersions", size=11, family=MONO)
text(344, 154, "1,000 entries per page", size=11.5)
text(344, 176, "each entry: Key + VersionId", size=11.5)
text(344, 198, "delete markers take an entry too", size=11.5)
text(344, 224, "3,000 versions measured:", size=11, fill=C["muted"])
text(344, 244, "3 pages · 3 requests", size=11, family=MONO)
text(344, 264, "2.2 s moto · 1.5 s SeaweedFS", size=11, family=MONO, fill=C["muted"])
text(344, 292, "the manifest is Key + VersionId pairs", size=11, fill=C["muted"])

# panel C — the batched delete
text(664, 132, "POST /?delete", size=11, family=MONO)
text(664, 154, "1,000 keys per request", size=11.5)
text(664, 176, "3,000 versions → 3 calls", size=11.5)
text(664, 200, "moto 5.2.7", size=11, family=MONO, fill=C["muted"])
text(664, 218, "0.33–0.48 s · 6–9 k/s", size=11, family=MONO)
text(664, 244, "SeaweedFS 4.50", size=11, family=MONO, fill=C["muted"])
text(664, 262, "25.4–26.5 s · 113–118/s", size=11, family=MONO)
text(664, 292, "1,001 keys: SeaweedFS 400", size=11, fill=C["accent"])

arrow(292, 200, 326, 200)
arrow(602, 200, 646, 200)

# ---- measured rows ----------------------------------------------------------
line(40, 330, 900, 330)
text(40, 352, "what was sent", size=10.5, fill=C["muted"], family=MONO)
text(430, 352, "what came back, 23 December 2026", size=10.5, fill=C["muted"], family=MONO)

rows = [
    ("3,000 versions, DeleteObjects", "3 requests · 326–481 ms moto · 25.4–26.5 s SeaweedFS"),
    ("300 versions, one DELETE each", "300 requests · 2.3–3.0 s on both servers"),
    ("1,001 keys in one DeleteObjects", "moto 200 accepted · SeaweedFS 400 MalformedXML"),
    ("DeleteObjects without Content-MD5", "both 200 · AWS documents the header as required"),
    ("DeleteObjects without VersionId", "adds a delete marker · frees no version"),
]
y = 382
for req, ans in rows:
    text(40, y, req, size=11, family=MONO)
    text(430, y, ans, size=11.5)
    y += 28

text(40, 534, "Measured with scripts/batch-delete-versions.py (boto3 1.45.7) against moto 5.2.7 and SeaweedFS 4.50; prices from the us-east-1 offer file of 10 December 2026.",
     size=10.5, fill=C["muted"])

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
    f'role="img" aria-labelledby="t">'
    f'<title id="t">A versioned key holds three versions; ListObjectVersions returns 1,000 entries '
    f'per page as Key and VersionId pairs, and DeleteObjects removes 1,000 of them per request — '
    f'3 requests for 3,000 versions, 326 to 481 ms on moto, about 26 s on SeaweedFS.</title>'
    f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>'
    + "".join(out)
    + "</svg>"
)

path = Path(__file__).resolve().parents[1] / "public" / "diagrams" / "batch-delete-versions-at-scale.svg"
path.write_text(svg, encoding="utf-8")
print(path, len(svg), "bytes")
