#!/usr/bin/env python3
"""Render public/diagrams/glacier-tiers-retrieval-bill.svg from the price model.

Every bar segment is computed from the rates in scripts/glacier-restore-cost.py:
one restore of a 10 TB archive, kept 7 days, us-east-1, offer file of
10 December 2026. Regenerate after re-running that script — the two must agree.
"""
from __future__ import annotations

import pathlib
import sys

INK, ACCENT, MUTED, RULE, CARD = "#020817", "#2563EB", "#64748B", "#E2E8F0", "#FFFFFF"

# label, retrieval, restored copy, requests, storage per month, note
ROWS = [
    ("Glacier Instant Retrieval", 300.00, 0.00, 0.00, 40.00, "not archived: no copy, $0.03/GB read"),
    ("Glacier Flexible — standard", 100.00, 53.67, 0.50, 36.00, "3–5 h, $0.01/GB"),
    ("Glacier Flexible — bulk", 0.00, 53.67, 0.00, 36.00, "5–12 h, retrieval free"),
    ("Deep Archive — standard", 200.00, 53.67, 0.50, 9.90, "12 h, $0.02/GB"),
    ("Deep Archive — bulk", 25.00, 53.67, 0.00, 9.90, "48 h, $0.0025/GB"),
]

W, H = 940, 440
X0, BAR_W, SCALE_MAX = 236, 520, 320.0
ROW_Y0, ROW_H, BAR_H = 96, 46, 26


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> int:
    px = BAR_W / SCALE_MAX
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="Cost of one 10 TB restore per storage class">',
        f'<rect width="{W}" height="{H}" fill="{CARD}"/>',
        f'<text x="24" y="34" font-family="Inter, system-ui, sans-serif" font-size="15" '
        f'font-weight="600" fill="{INK}">One 10 TB restore, kept 7 days</text>',
        f'<text x="24" y="55" font-family="Inter, system-ui, sans-serif" font-size="11.5" '
        f'fill="{MUTED}">us-east-1 · AWS price list published 10 December 2026 · '
        f'bar length = what the restore event costs</text>',
    ]

    # gridlines + axis values
    for v in range(0, 321, 40):
        x = X0 + v * px
        out.append(f'<line x1="{x:.1f}" y1="80" x2="{x:.1f}" y2="336" stroke="{RULE}" stroke-width="1"/>')
        out.append(f'<text x="{x:.1f}" y="356" font-family="Inter, system-ui, sans-serif" '
                   f'font-size="10.5" fill="{MUTED}" text-anchor="middle">${v}</text>')

    y = ROW_Y0
    for label, retrieval, copy, requests, storage, note in ROWS:
        total = retrieval + copy + requests
        out.append(f'<text x="222" y="{y + 11}" font-family="Inter, system-ui, sans-serif" '
                   f'font-size="12" fill="{INK}" text-anchor="end">{esc(label)}</text>')
        out.append(f'<text x="222" y="{y + 26}" font-family="Inter, system-ui, sans-serif" '
                   f'font-size="10.5" fill="{MUTED}" text-anchor="end">{esc(note)}</text>')

        cursor = X0
        for value, fill in ((retrieval, ACCENT), (copy, MUTED), (requests, RULE)):
            w = value * px
            if w <= 0:
                continue
            out.append(f'<rect x="{cursor:.1f}" y="{y}" width="{w:.1f}" height="{BAR_H}" fill="{fill}"/>')
            cursor += w
        out.append(f'<line x1="{X0}" y1="{y + BAR_H}" x2="{cursor:.1f}" y2="{y + BAR_H}" '
                   f'stroke="{INK}" stroke-width="1"/>')

        months = total / storage
        out.append(f'<text x="{cursor + 10:.1f}" y="{y + 12}" font-family="Inter, system-ui, sans-serif" '
                   f'font-size="12" font-weight="600" fill="{INK}">${total:,.2f}</text>')
        out.append(f'<text x="{cursor + 10:.1f}" y="{y + 30}" font-family="Inter, system-ui, sans-serif" '
                   f'font-size="10.5" fill="{MUTED}">{months:.1f} × its own month</text>')
        y += ROW_H

    # legend
    ly = 390
    lx = X0
    for fill, text in ((ACCENT, "retrieval fee, per GB"), (MUTED, "restored copy, 7 days at $0.023/GB-mo"),
                       (RULE, "restore requests")):
        out.append(f'<rect x="{lx}" y="{ly - 9}" width="10" height="10" fill="{fill}"/>')
        out.append(f'<text x="{lx + 16}" y="{ly}" font-family="Inter, system-ui, sans-serif" '
                   f'font-size="10.5" fill="{MUTED}">{esc(text)}</text>')
        lx += 16 + len(text) * 5.4 + 22

    out.append(f'<text x="24" y="{ly + 30}" font-family="Inter, system-ui, sans-serif" font-size="11" '
               f'fill="{INK}">The archive keeps billing while the copy exists: a week of restored '
               f'copies costs more than a month of archive storage.</text>')
    out.append("</svg>")

    dest = pathlib.Path(__file__).parent.parent / "public" / "diagrams" / "glacier-tiers-retrieval-bill.svg"
    dest.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{dest} · {dest.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
