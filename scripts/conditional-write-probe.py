#!/usr/bin/env python3
"""Conditional writes (If-None-Match / If-Match) probed as raw signed HTTP.

    pip install boto3 requests
    python3 scripts/conditional-write-probe.py http://127.0.0.1:18333 --label seaweedfs-4.50
    python3 scripts/conditional-write-probe.py http://127.0.0.1:15000 --label moto-5.2.6

The question this answers is not "does the SDK accept the parameter" — it does —
but "does the server actually perform the check". A store that ignores
`If-None-Match: *` answers 200 and overwrites the object, which turns every
create-if-absent lock built on top of it into a no-op that only fails under
concurrency. So the probe signs each request itself with SigV4 and prints the
status, the ETag and the error `<Code>` the server returned.

Rows are printed as TSV so two runs can be diffed:

    python3 scripts/conditional-write-probe.py ... --tsv > a.tsv
    python3 scripts/conditional-write-probe.py ... --tsv > b.tsv
    diff -y a.tsv b.tsv
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

ACCESS = "probeaccesskey"
SECRET = "probesecretkey0000"
REGION = "us-east-1"
BUCKET = "condwrite"  # a fresh bucket per run: see --suffix
SEED_KEY = "seed.bin"
BODY_A = b"aaaaaaaaaa"          # 10 bytes
BODY_B = b"bbbbbbbbbb"          # 10 bytes
PART = b"p" * (5 * 1024 * 1024)  # 5 MiB: the smallest legal non-final part

CREDS = Credentials(ACCESS, SECRET)


class Resp:
    def __init__(self, status: int, headers, content: bytes, reason: str):
        self.status_code = status
        self.headers = {k.lower(): v for k, v in headers}
        self.content = content
        self.reason = reason

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")


def raw(method: str, endpoint: str, path: str, *, headers=None, body=b"", query="", timeout=60) -> Resp:
    """Send one SigV4-signed request over `http.client`, with exactly the headers signed.

    No connection pool re-adds `Host`, no second `Content-Length`: what was signed
    is what the wire carried, so a 403 means the server rejected the condition and
    not that the signature drifted.
    """
    url = f"{endpoint.rstrip('/')}{path}{query}"
    u = urlsplit(url)
    h = dict(headers or {})
    h["Host"] = u.netloc
    # `Content-Length` is deliberately NOT signed (SeaweedFS leaves it out of its own
    # canonical request). `x-amz-content-sha256` IS: without it SeaweedFS hashes the
    # body differently from the way it signed, and every PUT carrying a payload
    # answers SignatureDoesNotMatch while an empty-bodied POST sails through.
    h["x-amz-content-sha256"] = hashlib.sha256(body).hexdigest()
    req = AWSRequest(method=method, url=url, headers=h, data=body)
    SigV4Auth(CREDS, "s3", REGION).add_auth(req)
    target = u.path + (f"?{u.query}" if u.query else "")
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    try:
        conn.request(method, target, body=body or None, headers=dict(req.headers))
        r = conn.getresponse()
        content = r.read()
        return Resp(r.status, r.getheaders(), content, r.reason)
    finally:
        conn.close()


def call(method: str, endpoint: str, path: str, *, headers=None, body=b"", query="", timeout=60):
    r = raw(method, endpoint, path, headers=headers, body=body, query=query, timeout=timeout)
    code = ""
    if b"<Error>" in r.content[:4000]:
        try:
            code = find_text(ET.fromstring(r.content), "Code")
        except ET.ParseError:
            code = "?"
    return r.status_code, r.headers.get("etag", ""), code, r.reason


def find_text(root: ET.Element, tag: str) -> str:
    """Text of the first element ending in `tag`, namespace prefixes ignored."""
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] == tag and el.text:
            return el.text
    return ""


def ensure_bucket(endpoint: str, bucket: str | None = None) -> None:
    bucket = bucket or BUCKET      # never bind BUCKET as a default: --suffix rewrites it after import
    st, _, code, _ = call("HEAD", endpoint, f"/{bucket}")
    if st == 404:
        call("PUT", endpoint, f"/{bucket}")


def etag_of(endpoint: str, path: str) -> str:
    st, etag, _, _ = call("HEAD", endpoint, path)
    return etag


def row(label: str, status: int, etag: str, code: str, expected: str) -> dict:
    return {
        "case": label,
        "status": status,
        "etag": etag.strip('"')[:12],
        "code": code,
        "aws_expects": expected,
        "agrees": "yes" if expected.startswith(str(status)) else "NO",
    }


def probe(endpoint: str) -> list[dict]:
    rows: list[dict] = []
    ensure_bucket(endpoint)
    b = f"/{BUCKET}"

    # ---- 1. create-if-absent on a key that does not exist -------------------
    st, et, code, _ = call("PUT", endpoint, f"{b}/create.bin",
                           headers={"If-None-Match": "*"}, body=BODY_A)
    rows.append(row("PUT absent key, If-None-Match: *", st, et, code, "200"))
    etag_a = et

    # ---- 2. same request, key now exists ------------------------------------
    st, et, code, _ = call("PUT", endpoint, f"{b}/create.bin",
                           headers={"If-None-Match": "*"}, body=BODY_B)
    rows.append(row("PUT existing key, If-None-Match: *", st, et, code, "412"))
    # did the second body land anyway?
    st2, et2, _, _ = call("HEAD", endpoint, f"{b}/create.bin")
    rows.append({"case": "  → object after refused write", "status": st2,
                 "etag": et2.strip('"')[:12], "code": "",
                 "aws_expects": f"unchanged ({etag_a.strip(chr(34))[:12]})",
                 "agrees": "yes" if et2.strip('"')[:12] == etag_a.strip('"')[:12] else "NO"})

    # ---- 3. If-Match with the right ETag ------------------------------------
    st, et, code, _ = call("PUT", endpoint, f"{b}/create.bin",
                           headers={"If-Match": etag_a}, body=BODY_B)
    rows.append(row("PUT If-Match: <current ETag>", st, et, code, "200"))

    # ---- 4. If-Match with a stale ETag --------------------------------------
    st, et, code, _ = call("PUT", endpoint, f"{b}/create.bin",
                           headers={"If-Match": '"0000000000000000000000000000dead"'}, body=BODY_A)
    rows.append(row("PUT If-Match: <stale ETag>", st, et, code, "412"))

    # ---- 5. If-Match on a key that does not exist ---------------------------
    st, et, code, _ = call("PUT", endpoint, f"{b}/never.bin",
                           headers={"If-Match": "*"}, body=BODY_A)
    rows.append(row("PUT absent key, If-Match: *", st, et, code, "404"))

    # ---- 6. plain PUT overwrites (the baseline) -----------------------------
    st, et, code, _ = call("PUT", endpoint, f"{b}/create.bin", body=BODY_A)
    rows.append(row("PUT existing key, no condition", st, et, code, "200"))

    # ---- 7. multipart completion, key created by another writer -------------
    call("PUT", endpoint, f"{b}/mpu.bin", body=BODY_A)          # the competing writer lands first
    r = raw("POST", endpoint, f"{b}/mpu.bin", query="?uploads")
    upload_id = ""
    if r.status_code == 200:
        try:
            upload_id = find_text(ET.fromstring(r.content), "UploadId")
        except ET.ParseError:
            upload_id = ""
    if upload_id:
        r = raw("PUT", endpoint, f"{b}/mpu.bin", query=f"?partNumber=1&uploadId={upload_id}", body=PART)
        st_part, etag_p1 = r.status_code, r.headers.get("ETag", "")
        if st_part != 200:
            rows.append({"case": f"UploadPart {st_part}", "status": st_part, "etag": "",
                         "code": "", "aws_expects": "200", "agrees": "NO"})
        parts_xml = (b"<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"
                     + etag_p1.encode() + b"</ETag></Part></CompleteMultipartUpload>")
        st, et, code, _ = call("POST", endpoint, f"{b}/mpu.bin", query=f"?uploadId={upload_id}",
                               headers={"If-None-Match": "*"}, body=parts_xml)
        rows.append(row("CompleteMultipartUpload, If-None-Match: *", st, et, code, "412"))
    else:
        rows.append({"case": "CreateMultipartUpload", "status": r.status_code, "etag": "",
                     "code": r.text[:60], "aws_expects": "200", "agrees": "NO"})

    # ---- 7b. the trap: the condition sent on CreateMultipartUpload only ------
    # R2 documents that these conditions are not retained with the upload id and
    # are never re-evaluated at completion; AWS does not support them on this
    # operation at all. So the completion carries no check and the object is
    # overwritten although the caller believes it asked for create-only.
    call("PUT", endpoint, f"{b}/mpu2.bin", body=BODY_A)     # another writer got there first
    _, et_before, _, _ = call("HEAD", endpoint, f"{b}/mpu2.bin")
    r = raw("POST", endpoint, f"{b}/mpu2.bin", query="?uploads", headers={"If-None-Match": "*"})
    up2 = ""
    if r.status_code == 200:
        try:
            up2 = find_text(ET.fromstring(r.content), "UploadId")
        except ET.ParseError:
            up2 = ""
    if up2:
        r = raw("PUT", endpoint, f"{b}/mpu2.bin", query=f"?partNumber=1&uploadId={up2}",
                body=PART, timeout=120)
        xml2 = (b"<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"
                + r.headers.get("etag", "").encode() + b"</ETag></Part></CompleteMultipartUpload>")
        st, et, code, _ = call("POST", endpoint, f"{b}/mpu2.bin", query=f"?uploadId={up2}", body=xml2)
        head_st, head_et, _, _ = call("HEAD", endpoint, f"{b}/mpu2.bin")
        replaced = head_et.strip('"') != et_before.strip('"')
        rows.append({"case": "complete w/o condition replaces the object", "status": st,
                     "etag": ("replaced " if replaced else "kept ") + head_et.strip('"')[:10],
                     "code": code, "aws_expects": "replaced (the trap)",
                     "agrees": "yes" if st == 200 and replaced else "NO"})
    else:
        rows.append({"case": "CreateMultipartUpload, If-None-Match: *", "status": r.status_code,
                     "etag": "", "code": find_text(ET.fromstring(r.content), "Code") if r.content else "",
                     "aws_expects": "412 or ignored", "agrees": "yes"})

    # ---- 8. versioned bucket, key hidden behind a delete marker -------------
    vb = BUCKET + "-v"
    ensure_bucket(endpoint, vb)
    call("PUT", endpoint, f"/{vb}", query="?versioning",
         body=b'<VersioningConfiguration><Status>Enabled</Status></VersioningConfiguration>')
    call("PUT", endpoint, f"/{vb}/dm.bin", body=BODY_A)
    call("DELETE", endpoint, f"/{vb}/dm.bin")                    # leaves a delete marker
    st, et, code, _ = call("PUT", endpoint, f"/{vb}/dm.bin",
                           headers={"If-None-Match": "*"}, body=BODY_B)
    rows.append(row("PUT over a delete marker, If-None-Match: *", st, et, code, "200"))

    # ---- 9. eight concurrent conditional writers, one absent key -----------
    key = f"{b}/race.bin"

    def one(i: int):
        st, et, code, _ = call("PUT", endpoint, key,
                               headers={"If-None-Match": "*"}, body=f"writer-{i:02d}".encode())
        return st

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(one, range(8)))
    wins = statuses.count(200)
    rows.append({"case": "8 concurrent If-None-Match writers", "status": f"{wins}x200",
                 "etag": "", "code": ",".join(str(s) for s in statuses),
                 "aws_expects": "1x200, 7x412",
                 "agrees": "yes" if wins <= 1 else "NO"})

    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoint")
    ap.add_argument("--label", default="endpoint")
    ap.add_argument("--suffix", default="",
                    help="appended to the bucket name so each run starts from an empty bucket")
    ap.add_argument("--tsv", action="store_true")
    a = ap.parse_args()

    if a.suffix:
        global BUCKET
        BUCKET = BUCKET + "-" + a.suffix
    rows = probe(a.endpoint)
    if a.tsv:
        for r in rows:
            print(f"{a.label}\t{r['case']}\t{r['status']}\t{r['etag']}\t{r['code']}\t{r['agrees']}")
    else:
        print(f"# {a.label}  ({a.endpoint})")
        print(f"{'case':46} {'status':10} {'aws':16} {'ok':4} {'code'}")
        for r in rows:
            print(f"{r['case']:46} {str(r['status']):10} {r['aws_expects']:16} {r['agrees']:4} {r['code']}")
        bad = sum(1 for r in rows if r["agrees"] == "NO")
        print(f"\n{bad} of {len(rows)} rows disagree with the AWS-documented answer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
