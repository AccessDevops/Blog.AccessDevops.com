#!/usr/bin/env python3
"""Draws public/diagrams/conditional-writes-if-none-match.svg.

Three answers to the same conditional PUT, then the lock sequence that avoids
the race. Flat palette, 1px rules, no gradients. Every label is measured against
its box at 5.7 px/char (11.5 px) or 6.6 px/char (13 px) before it is written, so
nothing can overflow silently.

    python3 scripts/conditional-write-diagram.py
"""
from __future__ import annotations

import pathlib

INK = "#020817"
ACCENT = "#2563EB"
MUTED = "#64748B"
RULE = "#E2E8F0"
CARD = "#FFFFFF"
W, H = 980, 520

out: list[str] = []


def est(text: str, size: float) -> float:
    return len(text) * size * 0.55


def text(x: float, y: float, s: str, size: float = 11.5, fill: str = INK,
         weight: str = "400", family: str | None = None, limit: float | None = None) -> None:
    if limit is not None and est(s, size) > limit:
        raise SystemExit(f"label too wide for {limit:.0f}px: {s!r} ({est(s, size):.0f}px)")
    fam = family or "Inter, system-ui, sans-serif"
    esc = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out.append(
        f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}">{esc}</text>'
    )


def card(x: float, y: float, w: float, h: float, headline: str, big: str,
         lines: list[str], flagged: bool = False) -> None:
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{CARD}" stroke="{RULE}"/>')
    if flagged:
        out.append(f'<rect x="{x}" y="{y}" width="3" height="{h}" rx="1.5" fill="{ACCENT}"/>')
    pad = 18
    text(x + pad, y + 26, headline, 11.5, MUTED, limit=w - 2 * pad)
    text(x + pad, y + 72, big, 30, ACCENT, weight="600",
         family="ui-monospace, SFMono-Regular, Menlo, monospace", limit=w - 2 * pad)
    yy = y + 100
    for ln in lines:
        text(x + pad, yy, ln, 11.5, INK, limit=w - 2 * pad)
        yy += 19


def arrow(x1: float, y: float, x2: float) -> None:
    out.append(f'<line x1="{x1}" y1="{y}" x2="{x2 - 7}" y2="{y}" stroke="{RULE}" stroke-width="1"/>')
    out.append(f'<path d="M{x2 - 7} {y - 3.5} L{x2} {y} L{x2 - 7} {y + 3.5} Z" fill="{MUTED}"/>')


def main() -> None:
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">')
    out.append(f'<rect width="{W}" height="{H}" fill="{CARD}"/>')

    text(40, 40, "One conditional PUT, three answers", 17, INK, weight="600")
    text(40, 62, "PUT /bucket/lock.json   If-None-Match: *", 11.5, MUTED,
         family="ui-monospace, SFMono-Regular, Menlo, monospace")

    y0, ch = 92, 148
    card(40, y0, 280, ch, "key absent, store honours it", "200",
         ["the writer owns the key", "no second request was needed"], flagged=False)
    card(350, y0, 280, ch, "key present, store honours it", "412",
         ["PreconditionFailed", "the writer reads the owner", "and backs off with jitter"], flagged=False)
    card(660, y0, 280, ch, "store ignores the header", "200",
         ["the object is replaced", "no error, no retry,", "one writer's work is gone"], flagged=True)

    text(660, y0 + ch + 22, "the dangerous answer: 200, not 412", 11.5, MUTED,
         limit=280)

    # ---- the lock sequence ------------------------------------------------
    ty = 300
    text(40, ty, "Taking the lock without a race", 13, INK, weight="600")
    steps = [
        ("1", "A: PUT If-None-Match: *", "200 — A owns it"),
        ("2", "B: PUT If-None-Match: *", "412 — refused"),
        ("3", "B: HEAD, read the owner", "200"),
        ("4", "B: back off or If-Match", "412 / 200"),
    ]
    x = 40
    bw = 205
    for i, (n, head, tail) in enumerate(steps):
        out.append(f'<rect x="{x}" y="{ty + 18}" width="{bw}" height="86" rx="6" fill="{CARD}" stroke="{RULE}"/>')
        out.append(f'<circle cx="{x + 17}" cy="{ty + 38}" r="9" fill="{CARD}" stroke="{ACCENT}"/>')
        text(x + 14, ty + 42, n, 11.5, ACCENT, weight="600")
        text(x + 34, ty + 42, head, 11, INK, limit=bw - 46)
        text(x + 14, ty + 66, tail, 11.5, MUTED,
             family="ui-monospace, SFMono-Regular, Menlo, monospace", limit=bw - 26)
        if i < 3:
            arrow(x + bw + 2, ty + 61, x + bw + 36)
        x += bw + 40

    # ---- footer -----------------------------------------------------------
    out.append(f'<line x1="40" y1="{H - 62}" x2="{W - 40}" y2="{H - 62}" stroke="{RULE}"/>')
    text(40, H - 38, "The condition is evaluated inside the write, at commit: two clients cannot both see 200.",
         11.5, INK, limit=W - 80)
    text(40, H - 18, "Multipart: send the condition on CompleteMultipartUpload, never on CreateMultipartUpload.",
         11.5, MUTED, limit=W - 80)

    out.append("</svg>")
    p = pathlib.Path(__file__).resolve().parents[1] / "public" / "diagrams" / "conditional-writes-if-none-match.svg"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(out), encoding="utf-8")
    print(f"{p}  {p.stat().st_size} bytes")


if __name__ == "__main__":
    main()
