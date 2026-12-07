#!/usr/bin/env python3
"""Emit public/diagrams/delete-markers-204-does-nothing.svg.

Flat fills, one accent, 1px rules, no external fonts. Body text is 11.5 px, so
keep every line under ~78 characters (5.7 px per character).
"""
from pathlib import Path

W, H = 940, 500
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
    s = (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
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


def arrow(x1, y1, x2, y2, label=None):
    """Right-pointing arrow with a 7 px head, label centred above it."""
    line(x1, y1, x2 - 7, y2, stroke=C["muted"])
    out.append(
        f'<path d="M{x2 - 8} {y2 - 4} L{x2} {y2} L{x2 - 8} {y2 + 4}" fill="none" '
        f'stroke="{C["muted"]}" stroke-width="1"/>'
    )
    if label:
        text((x1 + x2) / 2, y1 - 10, label, size=10.5, fill=C["muted"], family=MONO, anchor="middle")


# ---- header -----------------------------------------------------------------
text(40, 46, "What a DELETE without a versionId does to a versioned object", size=15.5, weight="600")
text(40, 66, "One key, three states. The bytes never move; only which version is current does.",
     size=11.5, fill=C["muted"])

# ---- three panels -----------------------------------------------------------
PT, PB = 92, 300          # panel top / bottom
panels = [(40, 250, "before"), (345, 250, "the request"), (650, 250, "after")]
for x, w, label in panels:
    rect(x, PT, w, PB - PT, fill=C["soft"], rx=8)
    text(x + 14, PT + 20, label, size=10.5, fill=C["muted"], family=MONO)

# panel 1: the object
rect(60, 132, 210, 62, fill=C["card"])
text(74, 158, "reports/q4.pdf", size=12.5, weight="600")
text(74, 178, "v1 · 5 MiB · current", size=11, fill=C["muted"], family=MONO)
text(60, 220, "one version, the object", size=11.5, fill=C["muted"])
text(60, 238, "the application sees", size=11.5, fill=C["muted"])

# panel 2: the request and its answer
text(359, 128, "DELETE /reports/q4.pdf", size=11, family=MONO)
text(359, 146, "no versionId", size=11, fill=C["muted"], family=MONO)
rect(359, 160, 222, 76, fill=C["card"])
text(371, 182, "204 No Content", size=11, family=MONO, weight="600")
text(371, 200, "x-amz-delete-marker: true", size=11, fill=C["muted"], family=MONO)
text(371, 218, "x-amz-version-id: m1", size=11, fill=C["muted"], family=MONO)

# panel 3: the marker on top, the data underneath
rect(670, 122, 210, 56, stroke=C["accent"], fill=C["card"])
text(684, 145, "m1 · delete marker", size=12, weight="600")
text(684, 163, "current · no data", size=11, fill=C["muted"], family=MONO)
rect(670, 186, 210, 56, fill=C["card"])
text(684, 209, "v1 · 5 MiB", size=12, weight="600")
text(684, 227, "noncurrent · still billed", size=11, fill=C["muted"], family=MONO)
text(670, 272, "GET now answers 404", size=11.5, fill=C["muted"])
text(670, 290, "the bytes are under it", size=11.5, fill=C["muted"])

arrow(300, 163, 340, 163)
arrow(605, 163, 645, 163)

# ---- what each request answers ---------------------------------------------
line(40, 322, 900, 322, stroke=C["rule"])
text(40, 344, "request", size=10.5, fill=C["muted"], family=MONO)
text(560, 344, "what comes back", size=10.5, fill=C["muted"], family=MONO)

rows = [
    ("GET /reports/q4.pdf", "404 NoSuchKey · x-amz-delete-marker: true", C["ink"]),
    ("GET /reports/q4.pdf?versionId=v1", "200 · 5 242 880 bytes, the same bytes", C["muted"]),
    ("DELETE (again, no versionId)", "204 · a second marker stacked on m1", C["ink"]),
    ("DELETE ?versionId=m1", "204 · m1 gone, v1 is current again", C["ink"]),
]
y = 370
for req, ans, fill in rows:
    text(40, y, req, size=11, family=MONO, fill=fill)
    text(560, y, ans, size=11.5, fill=fill)
    y += 26

text(40, 482, "Measured with scripts/delete-marker-probe.py against moto 5.2.7 and SeaweedFS 4.50.",
     size=10.5, fill=C["muted"])

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
    f'role="img" aria-labelledby="t">'
    f'<title id="t">A simple DELETE on a versioned object inserts a delete marker as the current '
    f'version; the data version stays and is still billed.</title>'
    f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>'
    + "".join(out)
    + "</svg>"
)

path = Path(__file__).resolve().parents[1] / "public" / "diagrams" / "delete-markers-204-does-nothing.svg"
path.write_text(svg, encoding="utf-8")
print(path, len(svg), "bytes")
