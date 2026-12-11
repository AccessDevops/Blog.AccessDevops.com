#!/usr/bin/env python3
"""Draw the versioning cost diagram: one object, 50 saves, 50 stored copies.

    python3 scripts/versioning-cost-diagram.py > public/diagrams/versioning-storage-cost-model.svg

Palette and type come from the publication's own rules: flat fills, 1px rules,
no gradients, no external fonts. The numbers are the ones the probe scripts
print (scripts/versioning-cost-probe.py, 50 saves of a 1,048,576-byte object).
"""
from __future__ import annotations

W, H = 960, 420
INK, ACCENT, MUTED, RULE, CARD = "#020817", "#2563EB", "#64748B", "#E2E8F0", "#FFFFFF"

out: list[str] = []
add = out.append


def text(x, y, s, size=11.5, weight=400, fill=INK, anchor="start", family="Inter, system-ui, sans-serif", spacing="0"):
    esc = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    add(
        f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}" letter-spacing="{spacing}">{esc}</text>'
    )


add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
    f'aria-label="One S3 object saved fifty times produces fifty complete copies; a file listing still shows one object">')
add(f'<rect width="{W}" height="{H}" fill="{CARD}"/>')

text(24, 38, "One 1 MiB object, saved 50 times", 22, 600, INK, spacing="-0.5")
text(24, 60, "versioning on; the last 8 bytes change on every save", 12.5, 400, MUTED)

# ---- panel A: what each save sends
add(f'<rect x="24" y="82" width="250" height="262" fill="{CARD}" stroke="{RULE}"/>')
text(40, 106, "What each save sends", 13, 600)
for i, (head, sub) in enumerate(
    (
        ("PUT 1", "1 MiB, the whole object"),
        ("PUT 2 … 49", "1 MiB each, 8 bytes apart"),
        ("PUT 50", "1 MiB, now the current version"),
    )
):
    y = 118 + i * 62
    add(f'<rect x="40" y="{y}" width="218" height="52" fill="{CARD}" stroke="{RULE}"/>')
    text(52, y + 21, head, 13, 600)
    text(52, y + 39, sub, 11.5, 400, MUTED)
text(40, 306, "An S3 object cannot be patched.", 11.5, 400, MUTED)
text(40, 322, "Each write replaces it; the old bytes stay.", 11.5, 400, MUTED)

# ---- arrow
add(f'<line x1="278" y1="213" x2="312" y2="213" stroke="{MUTED}" stroke-width="1"/>')
add(f'<polygon points="318,213 308,209 308,217" fill="{MUTED}"/>')

# ---- panel B: what the bucket keeps
add(f'<rect x="326" y="82" width="336" height="262" fill="{CARD}" stroke="{RULE}"/>')
text(342, 106, "What the bucket keeps", 13, 600)
top, step, h = 118, 4.4, 2.6
for i in range(50):
    y = top + i * step
    fill = ACCENT if i == 0 else RULE
    add(f'<rect x="342" y="{y:.1f}" width="196" height="{h}" fill="{fill}"/>')
text(552, 140, "50 versions", 12, 600)
text(552, 157, "1 MiB each", 11.5, 400, MUTED)
text(552, 174, "52,428,800 bytes", 11.5, 400, MUTED)
text(552, 191, "billed as Standard", 11.5, 400, MUTED)
text(342, 336, "Current version on top, in blue.", 11, 400, MUTED)

# ---- panel C: what a listing shows
add(f'<rect x="678" y="82" width="258" height="262" fill="{CARD}" stroke="{RULE}"/>')
text(694, 106, "What a listing shows", 13, 600)
add(f'<rect x="694" y="118" width="226" height="56" fill="{CARD}" stroke="{RULE}"/>')
text(706, 139, "quarterly.pdf", 13, 600)
text(706, 157, "1,048,576 bytes · 1 key", 11.5, 400, MUTED)
text(694, 195, "ListObjectsV2 returns one object.", 11.5, 400, INK)
text(694, 211, "The other 49 versions are billed", 11.5, 400, INK)
text(694, 227, "and never appear in it.", 11.5, 400, INK)
add(f'<line x1="694" y1="243" x2="920" y2="243" stroke="{RULE}" stroke-width="1"/>')
text(694, 264, "A 30-day noncurrent rule", 11.5, 600)
text(694, 281, "leaves about 31 copies,", 11.5, 400, MUTED)
text(694, 296, "62 % of the storage.", 11.5, 400, MUTED)
text(694, 318, "No rule leaves all 50.", 11.5, 400, MUTED)

text(24, 402,
     "Measured 11 December 2026 on SeaweedFS 4.50 and moto 5.2.7 · storage price from AWS us-east-1 offer 20261125152611",
     11, 400, MUTED)
add("</svg>")

print("\n".join(out))
