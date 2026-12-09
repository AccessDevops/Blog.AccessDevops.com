#!/usr/bin/env python3
"""Generate public/diagrams/re-enable-versioning-null-trap.svg.

Three states of one key, then the three requests that destroy the null slot.
Numbers come from scripts/null-version-probe.py run against SeaweedFS 4.50 on
9 December 2026: 5 MiB version, 3 MiB null write, 7 MiB replacement, 5 MiB
after re-enabling, then `DELETE ?versionId=null`.
"""
from pathlib import Path

W, H = 940, 552
INK, ACCENT, MUTED, RULE, CARD, MUTED_BG = "#020817", "#2563EB", "#64748B", "#E2E8F0", "#FFFFFF", "#F8FAFC"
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
add(f'<title id="t">One key across a versioning-suspended window: the null version slot is '
    f'replaced by every write and a plain DELETE while suspended destroys it.</title>')
add(f'<rect width="{W}" height="{H}" fill="{CARD}"/>')

text(40, 44, "What a versioning-suspended window leaves behind", 15.5, INK, 600)
text(40, 64, "One key, three states. The bar in accent is the null version — a slot, not a "
             "version ID.", 11.5, MUTED)

# --- three panels -----------------------------------------------------------
PX = [(40, 262), (339, 262), (638, 262)]
heads = ["never versioned", "suspended, two writes", "re-enabled, one write"]
for (x, w), head in zip(PX, heads):
    box(x, 92, w, 210, RULE, MUTED_BG)
    text(x + 14, 112, head, 10.5, MUTED, 400, MONO)

# panel 1: one object holding the null id
box(PX[0][0] + 20, 132, 222, 54)
text(PX[0][0] + 34, 155, "reports/q4.pdf", 12.5, INK, 600)
text(PX[0][0] + 34, 173, "versionId null · 5 MiB", 11, MUTED, 400, MONO)
text(PX[0][0] + 20, 214,
     "Existing objects keep the null ID", 11.5, MUTED)
text(PX[0][0] + 20, 232, "when versioning is turned on.", 11.5, MUTED)

# panel 2: two writes, the second replaces the first
box(PX[1][0] + 20, 132, 222, 40, RULE, CARD)
text(PX[1][0] + 34, 157, "null · 3 MiB  (replaced)", 11, MUTED, 400, MONO)
add(f'<line x1="{PX[1][0] + 30}" y1="153" x2="{PX[1][0] + 208}" y2="153" '
    f'stroke="{MUTED}" stroke-width="1"/>')
box(PX[1][0] + 20, 180, 222, 40, ACCENT, CARD)
text(PX[1][0] + 34, 205, "null · 7 MiB  (current)", 11, INK, 600, MONO)
text(PX[1][0] + 20, 244, "One slot, not two versions:", 11.5, MUTED)
text(PX[1][0] + 20, 262, "the 3 MiB is gone, no marker.", 11.5, MUTED)

# panel 3: null survives underneath, noncurrent
box(PX[2][0] + 20, 128, 222, 38, RULE, CARD)
text(PX[2][0] + 34, 152, "new version · 5 MiB · current", 11, INK, 600, MONO)
box(PX[2][0] + 20, 172, 222, 34, RULE, CARD)
text(PX[2][0] + 34, 194, "old version · 5 MiB · older", 11, MUTED, 400, MONO)
box(PX[2][0] + 20, 212, 222, 34, ACCENT, CARD)
text(PX[2][0] + 34, 234, "null · 7 MiB · unprotected", 11, INK, 600, MONO)
text(PX[2][0] + 20, 268, "3 versions, 17 825 792 B billed", 11.5, MUTED)

arrow(PX[0][0] + 272, 168, PX[1][0] - 2, 168)
arrow(PX[1][0] + 272, 168, PX[2][0] - 2, 168)

# --- bottom: the three requests that destroy the slot ----------------------
add(f'<line x1="40" y1="330" x2="900" y2="330" stroke="{RULE}" stroke-width="1"/>')
text(40, 352, "request while versioning is suspended", 10.5, MUTED, 400, MONO)
text(430, 352, "effect on the null slot", 10.5, MUTED, 400, MONO)
text(760, 352, "measured", 10.5, MUTED, 400, MONO)

rows = [
    ("PUT (any size, same key)", "content replaced, no new version", "3 MiB → 7 MiB"),
    ("DELETE (no versionId)", "null version removed, marker left", "0 versions, 1 marker"),
    ("Expiration (lifecycle)", "null marker replaces the null version", "documented"),
]
y = 380
for req, eff, meas in rows:
    text(40, y, req, 11, INK, 400, MONO)
    text(430, y, eff, 11.5, MUTED)
    text(760, y, meas, 11.5, INK, 400, MONO)
    y += 26

add(f'<line x1="40" y1="470" x2="900" y2="470" stroke="{RULE}" stroke-width="1"/>')
text(40, 492, "Re-enabling versioning does not repair the slot: the null version stays as a "
              "noncurrent version,", 11.5, MUTED)
text(40, 510, "billed as a whole object, until something deletes it by the literal "
              "versionId=null.", 11.5, MUTED)
text(40, 536, "Measured 9 December 2026 with scripts/null-version-probe.py against SeaweedFS "
              "4.50.", 10.5, MUTED)

add("</svg>")

Path(__file__).resolve().parent.parent.joinpath(
    "public/diagrams/re-enable-versioning-null-trap.svg"
).write_text("\n".join(out) + "\n", encoding="utf-8")
print("written")
