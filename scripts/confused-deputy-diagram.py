#!/usr/bin/env python3
"""Generate public/diagrams/cross-account-access-confused-deputy.svg.

Two trust policies for the same role, one service-principal bucket policy, and
the condition keys a cross-account AssumeRole actually carries. Key availability
comes from the IAM global condition reference read on 25 December 2026; the
local measurement behind the article is scripts/deputy-condition-probe.py.
"""
from pathlib import Path

W, H = 940, 648
INK, ACCENT, MUTED, RULE, CARD, BG = "#020817", "#2563EB", "#64748B", "#E2E8F0", "#FFFFFF", "#F8FAFC"
SANS = "Inter, system-ui, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, monospace"

out: list[str] = []
add = out.append


def text(x, y, s, size=11.5, fill=INK, weight=400, family=SANS, anchor="start"):
    add(f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>')


def box(x, y, w, h, stroke=RULE, fill=CARD):
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="1"/>')


def rule(x1, y, x2):
    add(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{RULE}" stroke-width="1"/>')


add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
    f'role="img" aria-labelledby="t">')
add('<title id="t">Two trust policies for one role and the condition keys a cross-account '
    'AssumeRole carries: the account as principal delegates to every identity in it, the role '
    'as principal names one; aws:SourceAccount and aws:SourceArn are absent unless a service '
    'principal makes the call.</title>')
add(f'<rect width="{W}" height="{H}" fill="{CARD}"/>')

text(24, 32, "Who can assume the role, and which key says so", 15.5, INK, 600)
text(24, 53, "Cross-account sts:AssumeRole · key availability from the IAM global condition reference, "
             "25 Dec 2026", 11.5, MUTED)

# --- A and B: two trust policies for the same role --------------------------
box(24, 74, 436, 198)
text(40, 96, "A · Principal names the account", 10.5, MUTED, 500, MONO)
text(40, 124, 'Principal: { AWS: "111122223333" }', 11, INK, 400, MONO)
text(40, 142, 'Action: sts:AssumeRole', 11, INK, 400, MONO)
text(40, 160, 'Condition: none', 11, MUTED, 400, MONO)
text(40, 194, "That account's admin grants sts:AssumeRole", 11.5, INK)
text(40, 210, "to whichever user or role it creates.", 11.5, INK)
text(40, 236, "Delegation to the whole account, not to one identity.", 11, MUTED)

box(480, 74, 436, 198)
text(496, 96, "B · Principal names one role", 10.5, MUTED, 500, MONO)
text(496, 124, 'Principal: { AWS: "…:role/audit-reader" }', 11, INK, 400, MONO)
text(496, 142, 'Condition: StringEquals', 11, INK, 400, MONO)
text(496, 160, '  sts:ExternalId: "c7f3…"', 11, INK, 400, MONO)
text(496, 194, "Only that role, and only a caller holding the", 11.5, INK)
text(496, 210, "external ID the third party issued to you.", 11.5, INK)
text(496, 236, "Recreating the role breaks the trust: its ID changes.", 11, MUTED)

# --- C: the same guard, used where it applies --------------------------------
box(24, 292, 892, 118)
text(40, 314, "C · A service principal in a bucket policy: CloudTrail writing your bucket",
     10.5, MUTED, 500, MONO)
text(40, 342, 'Principal: { Service: "cloudtrail.amazonaws.com" }', 11, INK, 400, MONO)
text(40, 360, 'Condition: { StringEquals: { aws:SourceAccount: "111122223333" } }',
     11, INK, 400, MONO)
text(40, 388, "Here aws:SourceAccount is present — only a call made directly by a service "
              "principal carries it.", 11.5, INK)

# --- the request context on a cross-account AssumeRole -----------------------
text(24, 438, "What the request context holds for a cross-account AssumeRole", 12, INK, 600)
text(24, 462, "Condition key", 10.5, MUTED, 500, MONO)
text(300, 462, "value in the request context", 10.5, MUTED, 500, MONO)
rule(24, 472, 916)

rows = [
    ("aws:PrincipalAccount", "the caller's account — present on every request", INK),
    ("aws:PrincipalArn", "the role ARN, not the assumed-role session ARN", INK),
    ("sts:ExternalId", "the string passed to AssumeRole, 2 to 1224 chars", INK),
    ("aws:SourceAccount", "absent — only a service-principal call carries it", MUTED),
    ("aws:SourceArn", "absent — only a service-principal call carries it", MUTED),
]
y = 494
for key, value, colour in rows:
    text(24, y, key, 11, colour, 400, MONO)
    text(300, y, value, 11.5, colour)
    y += 26

rule(24, 628, 916)
text(24, 642, "Absent key: StringEquals is false, StringNotEquals matches — pair a negated guard "
              "with Null.", 11, MUTED)

add("</svg>")
Path("public/diagrams/cross-account-access-confused-deputy.svg").write_text(
    "\n".join(out) + "\n", encoding="utf-8")
print("wrote public/diagrams/cross-account-access-confused-deputy.svg")
