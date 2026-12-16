#!/usr/bin/env python3
"""Render public/diagrams/early-deletion-minimum-durations.svg.

Rates come from the same offer file and the same code as
scripts/early-delete-model.py, so the picture cannot drift from the table in
the article: 1 TiB (1,024 GB) in 1,024 objects, deleted on day 7, us-east-1,
offer file published 10 December 2026.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

INK, ACCENT, MUTED, RULE, CARD = "#020817", "#2563EB", "#64748B", "#E2E8F0", "#FFFFFF"
W, H = 940, 672

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("edm", HERE / "early-delete-model.py")
edm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edm)  # type: ignore[union-attr]

SIZE, DAYS = 1024.0, 7


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def txt(x, y, s, size=12, fill=INK, anchor="start", weight="400", family="Inter, system-ui, sans-serif"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>')


def main() -> int:
    offer = edm.load(None)
    p = edm.prices(offer)
    standard = p["TimedStorage-ByteHrs"]
    rows = [(label, p[sk], minimum, p[ek]) for label, sk, ek, minimum, _ in edm.CLASSES]
    rows.append(("Glacier Deep Archive", edm.DEEP_ARCHIVE_STORAGE, 180, edm.DEEP_ARCHIVE_STORAGE))

    X0, BAR_W, MAX_DAYS = 250.0, 600.0, 180.0
    px = BAR_W / MAX_DAYS
    y = 108.0
    row_h = 50.0
    bar_h = 24.0

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="Days billed when a 1 TiB object is deleted on day 7, and the day '
        f'each storage class stops costing more than S3 Standard">',
        f'<rect width="{W}" height="{H}" fill="{CARD}"/>',
        txt(24, 32, "Billed for the minimum, not for the days used", 15, INK, weight="600"),
        txt(24, 53, f"us-east-1 · S3 offer file published {offer['publicationDate'][:10]} · "
                    "1 TiB in 1,024 objects, deleted on day 7", 11.5, MUTED),
        txt(24, 86, "Days billed, and what the class costs for that", 12, INK, weight="600"),
    ]

    std_cost = standard * DAYS / 30 * SIZE

    # gridlines at 0/30/60/90/120/150/180 days
    for d in range(0, 181, 30):
        x = X0 + d * px
        out.append(f'<line x1="{x:.1f}" y1="96" x2="{x:.1f}" y2="{y + 5 * row_h - 12:.1f}" '
                   f'stroke="{RULE}" stroke-width="1"/>')
        out.append(txt(x, y + 5 * row_h + 2, f"{d}", 10.5, MUTED, "middle"))

    for i, (label, rate, minimum, early) in enumerate(rows):
        ry = y + i * row_h
        cost = rate * max(DAYS, minimum) / 30 * SIZE
        out.append(txt(236, ry + 12, label, 12, INK, "end"))
        out.append(txt(236, ry + 27, f"min {minimum} d · ${rate:.5f}/GB-mo", 10.5, MUTED, "end"))
        # used days
        used_w = DAYS * px
        min_w = minimum * px
        out.append(f'<rect x="{X0:.1f}" y="{ry:.1f}" width="{used_w:.1f}" height="{bar_h}" fill="{ACCENT}"/>')
        out.append(f'<rect x="{X0 + used_w:.1f}" y="{ry:.1f}" width="{min_w - used_w:.1f}" '
                   f'height="{bar_h}" fill="{RULE}" stroke="{MUTED}" stroke-width="1"/>')
        out.append(txt(X0 + 4, ry + 16, "7 d", 10.5, CARD, "start"))
        out.append(txt(X0 + min_w + 12, ry + 16, f"${cost:,.2f}", 12, INK, "start", "600"))
        out.append(txt(X0 + min_w + 12, ry + 31, f"{minimum} d billed", 10.5, MUTED, "start"))

    # break-even lollipops
    y2 = 430.0
    out.append(txt(24, y2 - 18, "Delete before this day and the minimum costs more than staying in S3 Standard",
                   12, INK, weight="600"))
    AX0, AXW, AX_DAYS = 250.0, 600.0, 20.0
    ax_px = AXW / AX_DAYS
    top, step = y2 + 6, 34.0
    for d in range(0, 21, 5):
        x = AX0 + d * ax_px
        out.append(f'<line x1="{x:.1f}" y1="{top - 2:.1f}" x2="{x:.1f}" y2="{top + 5 * step - 12:.1f}" '
                   f'stroke="{RULE}" stroke-width="1"/>')
        out.append(txt(x, top + 5 * step + 2, f"day {d}", 10.5, MUTED, "middle"))
    for i, (label, rate, minimum, early) in enumerate(rows):
        ry = top + i * step
        be = minimum * rate / standard
        out.append(txt(236, ry + 12, label, 12, INK, "end"))
        out.append(f'<line x1="{AX0:.1f}" y1="{ry:.1f}" x2="{AX0 + be * ax_px:.1f}" y2="{ry:.1f}" '
                   f'stroke="{MUTED}" stroke-width="1"/>')
        out.append(f'<circle cx="{AX0 + be * ax_px:.1f}" cy="{ry:.1f}" r="4" fill="{ACCENT}"/>')
        out.append(txt(AX0 + be * ax_px + 10, ry + 4, f"day {be:.1f}", 10.5, INK, "start"))

    out.append(txt(24, H - 18, "Break-even day = minimum days × class $/GB-mo ÷ S3 Standard $/GB-mo, storage only; "
                               "transition requests excluded.", 10.5, MUTED))
    out.append("</svg>")
    dest = HERE.parent / "public" / "diagrams" / "early-deletion-minimum-durations.svg"
    dest.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {dest} ({dest.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
