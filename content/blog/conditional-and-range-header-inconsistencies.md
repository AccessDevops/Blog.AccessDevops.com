---
title: "If-Range and 416: what S3 providers get wrong on resume"
description: "Measured on two S3 implementations: a stale If-Range still returns 206, so a resumed download glues the old head to the new tail. Plus the 412 and 416 differences."
date: 2026-12-02
author: "Clement Baranger"
tags: ["s3", "interop", "api"]
guide: s3-error-codes
related: [path-style-versus-virtual-hosted, etag-is-not-md5-on-multipart]
---

A 4.2 GB download dies at 71%. The client reconnects, asks for the bytes after offset 2.98 GB, and adds `If-Range` to say which object it started on. The server answers `206 Partial Content`, the transfer completes, the file lands on disk with no error in the log. The corruption surfaces the next morning, when the archive fails to extract.

## The short version

- A resumed download sends two headers: `Range: bytes=N-` for the tail of the file, and `If-Range` for "only if the object is still the one I started on".
- The HTTP standard is unambiguous: when `If-Range` does not match, the server must ignore `Range` and send the whole current object with `200`. A client then restarts instead of splicing.
- Measured on 2 December 2026, a SeaweedFS 4.50 server and a moto 5.2.6 endpoint both ignored a stale `If-Range` and returned `206` with the tail of the new object. The reassembled file was `01234FGHIJ` — five bytes of version 1 followed by five bytes of version 2.
- `If-Range` appears nowhere in the Amazon S3 API reference, nor in the compatibility tables of Cloudflare R2, Backblaze B2 or MinIO. Every client sends it; no provider documents what it does with it.
- The cost is one silently corrupt file per interrupted transfer that crosses an overwrite — no error code, no retry, and the checksum failure lands hours later.

## What actually happens

S3 has a documented conditional vocabulary. The GetObject page lists `If-Match`, `If-None-Match`, `If-Modified-Since` and `If-Unmodified-Since`, each with its status code: "Return the object only if its entity tag (ETag) is the same as the one specified in this header; otherwise, return a 412 Precondition Failed error." `If-None-Match` answers `304 Not Modified`, and the page even settles the precedence question — when `If-Match` evaluates true and `If-Unmodified-Since` evaluates false, "S3 returns 200 OK and the data requested".

`If-Range` is not on that list. Not with a caveat, not in a note: the string does not occur on the page, and the same absence holds in Cloudflare R2's S3 compatibility matrix, which ticks `If-Match`, `If-Modified-Since`, `If-None-Match` and `If-Unmodified-Since` per operation but never `If-Range`, and on Backblaze's S3 Get Object reference, whose request-header table lists no conditional header at all.

HTTP does specify the behaviour, in RFC 9110 section 13.1.5: "A recipient of an If-Range header field MUST ignore the Range header field if the If-Range condition evaluates to false. Otherwise, the recipient SHOULD process the Range header field as requested." The mechanism exists for this case: the client holds a partial copy, the object changed, and the standard hands it the whole new object in one round trip instead of a `412` and a second request.

A provider that implements only the four documented conditionals answers a stale `If-Range` the way it answers any other Range request: with the bytes of the *current* object. The bytes are internally consistent, the `Content-Range` header is correct, and the client has no way to know the head it already wrote came from a different version.

I measured that on two implementations, with [scripts/conditional-header-probe.py](https://github.com/Accessdevops/Blog.AccessDevops.com/blob/main/scripts/conditional-header-probe.py), which signs each request itself with SigV4 because boto3 refuses to send a multi-range header or an `If-Range` at all — an SDK-level `ParamValidationError` would have been mistaken for a server answer. The object was 10 bytes, `0123456789`.

![Two request lanes: a matching If-Range yields 206 with the tail of the same version, a stale one should yield 200 with the whole new object but measured as 206 with the new tail, so the assembled file mixes five bytes of each version](/diagrams/conditional-and-range-header-inconsistencies.svg)

| Request | SeaweedFS 4.50 | moto 5.2.6 | AWS documents |
| --- | --- | --- | --- |
| `Range: bytes=0-3` | 206, `bytes 0-3/10` | 206, `bytes 0-3/10` | 206 |
| `Range: bytes=50-60` | 416 `InvalidRange`, `bytes */10` | 416 `InvalidRange`, no `Content-Range` | 416 |
| `Range: bytes=0-1,4-5` | 200, whole object | 200, whole object | not a multi-range server |
| `Range: bytes=0-` on a 0-byte object | 416 `InvalidRange` | 416 `InvalidRange` | 416 |
| `If-Match: <current>` | 200 | 200 | 200 |
| `If-Match: <stale>` | 412 `PreconditionFailed` | 412 `PreconditionFailed` | 412 |
| `If-Match: *` on an existing object | 200 | 412 `PreconditionFailed` | `*` matches any representation, per RFC |
| `If-Match` true + `If-Unmodified-Since` false | 200 | 412 `PreconditionFailed` | 200 |
| `Range` + stale `If-Range` | 206, `bytes 5-9/10` | 206, `bytes 5-9/10` | no documented behaviour |
| `HEAD` + `Range` | 206, `bytes 0-3/10` | 206, `bytes 0-3/10` | no documented behaviour |

## Where it bites

**The splice.** Same script, one key, two versions. Download bytes 0-4 of `0123456789`, overwrite the key with `ABCDEFGHIJ`, then resume at byte 5 with `If-Range` holding version 1's ETag:

```
# splice: v1="781e5e245d69b566979b86e28d23f2c7" v2="e86410fa2d6e2634fd8ac5f4b3afe7f3"
#        head=206 tail=206 bytes 5-9/10 intact=False
# reassembled: b'01234FGHIJ'
```

Both implementations produced the same nine-character file, and neither version of the object ever looked like that. The response even carried the correct new ETag — a client that compares the `ETag` on the `206` against the one it sent can catch this, which is the one guard available.

**`If-Match: *` treated as a literal ETag.** RFC 9110 defines the asterisk as "at least one current representation of the target resource". SeaweedFS got that right and answered `200`; moto compared the literal string and answered `412`, which a client reads as "the object vanished" when the real meaning is "the object is there".

**Precondition precedence.** AWS documents that a true `If-Match` wins over a false `If-Unmodified-Since`, and RFC 9110 section 13.2.2 orders them the same way: if `If-Match` is true, skip to step 3 and never evaluate the date. moto evaluated both and returned `412`. A client that sends both — the usual belt-and-braces of a cautious backup job — gets a 412 on an unchanged object.

**416 without `Content-Range`.** RFC 9110 says a server answering 416 to a byte range "SHOULD generate a Content-Range header field specifying the current length of the selected representation", and its own example is `Content-Range: bytes */47022`. SeaweedFS sent `bytes */10`; moto sent none. A resuming client that uses the `416` to learn the real object size — the pattern that makes a truncated local file detectable — has nothing to read on one of the two.

**`HEAD` with a `Range`.** Cloudflare documents "Range (has no effect in HeadObject)", so a `HEAD` there describes the whole object. Both measured implementations answered `206` with the range's length. A size check built on `HEAD` therefore reads 4 bytes where the file is 10, depending on the provider.

**A zero-byte object.** Every resumable download loop eventually meets an empty file, and `Range: bytes=0-` on it is unsatisfiable: both implementations answered `416 InvalidRange` with `bytes */0`. A retry loop that treats 416 as a transient error spins forever on a file that is legitimately empty.

This is the normal path of a download manager or a `sync` job resuming after a dropped connection — the same code path that [a change in how the bucket's name is spelled](/blog/path-style-versus-virtual-hosted) already breaks once per provider.

## Doing it right

1. Never treat "the transfer completed" as "the file is correct". Verify size and a checksum after every resume, not only after a fresh download — the splice above produces a file of exactly the right length.
2. Re-validate before asking for the tail, instead of trusting `If-Range` to do it:

```python
import boto3

s3 = boto3.client("s3", endpoint_url="https://<account>.r2.cloudflarestorage.com",
                  region_name="auto")

def resume_offset(bucket: str, key: str, local_bytes: bytes, saved_etag: str) -> int:
    """Byte offset to resume from, or 0 when the local file must be discarded."""
    head = s3.head_object(Bucket=bucket, Key=key)
    if head["ETag"] != saved_etag:
        return 0                                  # the object changed: start over
    if head["ContentLength"] < len(local_bytes):
        return 0                                  # the object shrank: start over
    return len(local_bytes)
```

   Same ETag and a remote object at least as long as what is on disk. An ETag is not always the MD5 — [multipart uploads give it a dash-suffixed composite](/blog/etag-is-not-md5-on-multipart) — but it changes when the object changes, which is what you need.

3. If you do send `If-Range`, read the `ETag` on the `206` response and throw the bytes away when it differs from the one you sent. That check costs one header comparison and is the only protection available on a provider that ignores the header.
4. Distinguish the 416 cases. `Content-Range: bytes */0` means the object is empty, not that the request was wrong: create the empty file and stop retrying.
5. Read the object's length from `Content-Length` on a `HEAD` sent without `Range`.
6. Probe the endpoint before you rely on it:

```bash
python3 scripts/conditional-header-probe.py https://<endpoint> --label <provider>
```

   It prints one TSV row per request, so two providers diff cleanly and an upgrade regression stays visible.

## How S3 Explorer fits

The per-request metrics dashboard counts the API calls a session generates — `LIST`, `GET` and the rest — locally in the app, so a resume loop that keeps retrying a `416` shows up as a `GET` count climbing while no object ever finishes. The object panel's Metadata and Versions tabs show the current ETag and, in a versioned bucket, which version is current, which is the comparison step 2 above asked your code to make. The same `412` and `416` codes, walked against AWS, R2, MinIO and Ceph, are in [the S3 error-code guide](https://s3explorer.accessdevops.com/guides/s3-error-codes/?utm_source=blog&utm_medium=in_article&utm_campaign=conditional-and-range-header-inconsistencies).

## Checklist

- [ ] Every resumed download ends with a size check and a checksum, not just an exit code of 0.
- [ ] The client stores the ETag of the version it started on, and re-reads the ETag before asking for the tail.
- [ ] When `If-Range` is sent, the `ETag` on the `206` response is compared with the one sent.
- [ ] `416` with `Content-Range: bytes */0` is handled as an empty object, not as a transient failure.
- [ ] Object size is read from `Content-Length` on a `HEAD` without `Range`.
- [ ] Multi-range requests are not assumed to work anywhere.
- [ ] `scripts/conditional-header-probe.py` has been run against the actual endpoint, and its output kept.
