---
title: "If-None-Match: the S3 lock some stores only pretend to honour"
description: "AWS, R2, MinIO and B2 answer this header differently. An 11-row probe you can rerun, the 412 to expect, and the store that answers 200 and overwrites."
date: 2026-12-04
author: "Clement Baranger"
tags: ["s3", "api", "interop"]
guide: s3-error-codes
related: [conditional-and-range-header-inconsistencies, etag-is-not-md5-on-multipart]
---

Two workers, one key. Each lists the prefix, sees nothing, and writes its result. The second write replaces the first, both clients log success, and nothing records the loss. The fix is one request header — and the reason it is not everywhere is that much of the "S3-compatible" market answers `200` to it.

## The short version

- `If-None-Match: *` on a `PUT` means "create this key only if it does not exist yet". The store answers `200` if it created the object and `412 Precondition Failed` if the key was already there.
- The check happens inside the write, on the server. Two clients sending it in the same millisecond cannot both receive `200`. That is what separates it from a `HEAD` followed by a `PUT`.
- It is not a portable part of the S3 API. Backblaze B2 answers `501 NotImplemented`, MinIO shipped a release that skipped the check when the key was absent, and a store that ignores the header answers `200` and overwrites.
- The failure has no signature: the object is replaced, the losing writer sees success, and the loss surfaces in an audit months later, or never.
- Conditional writes cost nothing extra; the attempts do. A lock loop at ten writes a second runs 864,000 `PUT`s a day — $4.32 in us-east-1 at $0.005 per 1,000 ([AWS S3 pricing](https://aws.amazon.com/s3/pricing/), 4 December 2026).

## What actually happens

AWS documents conditional writes on three write operations: `PutObject`, `CompleteMultipartUpload` and `CopyObject`. The [user guide](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) gives the contract. With `If-None-Match: *`, the write succeeds when no object exists at the key and fails with `412 Precondition Failed` when one does. In a versioned bucket, a key whose current version is a delete marker counts as absent. If two conditional writes race, "the first write operation to finish succeeds" and the rest get `412`.

The second form is compare-and-swap. `If-Match: "<etag>"` commits only if the object still carries the ETag you read: a mismatch is `412`, and a key with no current version answers `404 NoSuchKey` rather than `412`. When AWS detects a real race it may answer `409 ConditionalRequestConflict` instead — retry the `PutObject`, but for `CompleteMultipartUpload` the upload id is spent and the upload has to be re-initiated.

Two rules there matter. Failed requests are billed at normal rates, so a lock loop that always loses is still a bill. And an in-progress multipart upload is not an object: a conditional `PUT` can land while another client's upload is half-sent, and its completion then overwrites it. The condition has to travel on `CompleteMultipartUpload` itself.

![Three outcomes of one conditional PUT: 200 when the key is absent, 412 when the store honours the condition and the key exists, and 200 with the object replaced when the store ignores the header; below, the four-step sequence that takes a lock without a race](/diagrams/conditional-writes-if-none-match.svg)

The alternative people write instead — `HEAD`, then `PUT` — is not a weaker version of this, it is a different program. Between the `HEAD` that returns `404` and the `PUT` that follows, another writer can create the key, and both clients conclude they won. The window is one round trip wide, which on a cross-region bucket is tens of milliseconds. The same header on a `GET` is a cache validator instead, and that side of the family is where implementations disagree most, as [the If-Range and 416 probes show](/blog/conditional-and-range-header-inconsistencies).

## Where it bites

I signed eleven requests myself on 4 December 2026 and ran them against two implementations: a SeaweedFS 4.50 server and a `moto_server` 5.2.6 endpoint. The script is [scripts/conditional-write-probe.py](https://github.com/Accessdevops/Blog.AccessDevops.com/blob/main/scripts/conditional-write-probe.py); it signs with SigV4 and prints status, ETag and error `<Code>` per row, because an SDK's refusal to send a header is not a server's answer.

```bash
pip install boto3
python3 scripts/conditional-write-probe.py http://127.0.0.1:18335 --label seaweedfs-4.50
python3 scripts/conditional-write-probe.py http://127.0.0.1:15000 --label moto-5.2.6
```

| Request | SeaweedFS 4.50 | moto 5.2.6 | AWS documents |
| --- | --- | --- | --- |
| `PUT` absent key, `If-None-Match: *` | 200 | 200 | 200 |
| `PUT` existing key, `If-None-Match: *` | 412 `PreconditionFailed` | 412 `PreconditionFailed` | 412 |
| `PUT` `If-Match: <current ETag>` | 200 | 200 | 200 |
| `PUT` `If-Match: <stale ETag>` | 412 | 412 | 412 |
| `PUT` absent key, `If-Match: *` | 404 `NoSuchKey` | 404 `NoSuchKey` | 404 |
| `PUT` existing key, no condition | 200, overwritten | 200, overwritten | 200 |
| `CompleteMultipartUpload`, `If-None-Match: *` | 412 | 412 | 412 |
| complete without a condition, key created earlier | 200, object replaced | 200, object replaced | overwrite |
| `PUT` over a delete marker, `If-None-Match: *` | 200 | 200 | 200 |
| 8 concurrent create-only writers | 1×200, 7×412 | 1×200, 7×412 | 1×200 |

Both servers reproduced every documented answer. That is the good news and the warning: a mock passing all eleven rows says nothing about the store you deploy on. The ninth row is the trap; the last is what separates a lock from a hope.

**`501 NotImplemented`.** Backblaze B2 does not implement the header. ClickHouse 26.8 began writing its backup `.lock` with `If-None-Match: *`, so every `BACKUP ... TO S3` aimed at B2 now fails there: "A header you provided implies functionality that is not implemented" ([ClickHouse #127483](https://github.com/ClickHouse/ClickHouse/issues/127483), 22 October 2026). The report names Infomaniak and Alibaba OSS too, and notes that Proxmox Backup Server ships a "Skip If-None-Match header" option. The ecosystem's answer to a store without conditional writes is to turn the lock off.

**A build that accepted everything.** MinIO's conditional writes predate AWS's by eighteen months, yet a developer found `PUT` with `If-Match: fake` against a *missing* key returning `200` and creating the object on `RELEASE.2025-07-23T15-54-02Z`, where AWS answers `404 NoSuchKey` and Ceph `412` ([minio#21526](https://github.com/minio/minio/issues/21526)). Fixed on 6 September 2025 and released the next day, with a second fix for multipart. Until then the lock only worked when the object already existed — the case a lock is least needed for. MinIO's [compatibility table](https://docs.min.io/aistor/developers/s3-api-compatibility/) still omits `CompleteMultipartUpload` from the conditional headers.

**The condition in the wrong place.** Cloudflare R2 accepts conditional headers on `CreateMultipartUpload`, and its [documentation](https://developers.cloudflare.com/r2/api/s3/conditional-operations/) says why that is not enough: "Conditions are not stored with the upload ID and are not re-evaluated when the upload completes." AWS does not support them there at all. Row nine is what follows: another writer created the key mid-upload, the completion carried no condition, and the object was replaced on both servers.

**The ambiguous write.** If the connection drops before the response arrives, the write may still have committed, and a later `HEAD` returning `404` proves nothing. R2 documents the fix: attach a unique `x-amz-meta-write-id` and retry the same conditional `PUT`. `200` means the retry committed; `412` with a matching write id means the original did; `412` with another id means a different client owns the key.

**The ETag you compare is not always an MD5.** `If-Match` compares ETags, and the ETag of a multipart object is a composite digest, so a client that computes the local MD5 and sends it will get a `412` on an object it just wrote itself — [the ETag trap, measured](/blog/etag-is-not-md5-on-multipart). Read the ETag from `HEAD` and send it back verbatim.

**A signature that reads as a rejection.** My first run answered `SignatureDoesNotMatch` on every `PUT` while an empty-bodied `POST` sailed through: a hand-signed request that omits `x-amz-content-sha256` gets hashed differently by the server than by the client. The SDKs set that header; a hand-written probe must, or a signing bug looks like a policy bug for an afternoon.

## Doing it right

1. **Probe the endpoint before you trust it.** Run the script against every endpoint the application writes to, in CI when CI can reach it. Treat a `200` where `412` is documented, or a `501`, as a hard stop: fail closed, never fall back to an unconditional `PUT`.

```bash
python3 scripts/conditional-write-probe.py https://s3.example.internal \
    --label prod-endpoint --suffix "$(date +%s)" | tail -3
# 0 of 11 rows disagree with the AWS-documented answer
```

2. **Take the lock with an identity and an expiry.** One object per lock name, created create-only, carrying who owns it and when the lease dies. The header is the only decision point; the metadata is what a human reads at 03:00.

```python
import boto3, uuid
from botocore.exceptions import ClientError

s3 = boto3.client("s3", endpoint_url=ENDPOINT)
write_id = uuid.uuid4().hex

try:
    s3.put_object(
        Bucket="pipelines", Key="locks/nightly.json",
        Body=b'{"owner":"worker-3","expires":"2026-12-04T23:10:00Z"}',
        ContentType="application/json",
        Metadata={"write-id": write_id},
        IfNoneMatch="*",
    )
except ClientError as exc:
    code = exc.response["Error"]["Code"]
    if code == "PreconditionFailed":           # 412 — the lock is held
        held = s3.head_object(Bucket="pipelines", Key="locks/nightly.json")
        backoff_with_jitter(held["Metadata"].get("expires"))
    elif code == "ConditionalRequestConflict":  # 409 — a race, retry
        backoff_with_jitter(None)
    elif code == "NotImplemented":              # 501 — header not implemented
        raise SystemExit("endpoint does not implement conditional writes")
    else:
        raise
```

3. **Update with compare-and-swap.** `HEAD` the object, keep its ETag, write with `If-Match` carrying that exact ETag. A `412` means someone changed it in between: refetch and decide, do not blind-retry the same body. A `404` is a different branch.

4. **Put the multipart condition on the completion.** Compute the parts, then `CompleteMultipartUpload` with `If-None-Match: *`. Expect the failure to cost the whole upload: R2 aborts the upload on a condition failure, so every part goes again.

5. **Enforce it centrally on AWS.** Bucket policies accept the `s3:if-none-match` and `s3:if-match` condition keys ([announced 25 November 2024](https://aws.amazon.com/about-aws/whats-new/2024/11/amazon-s3-enforcement-conditional-write-operations-general-purpose-buckets/)), so any write without the header can be rejected. "The client forgot" becomes a `403`, not a lost object.

6. **Bound the loop.** Jitter the backoff, cap the deadline, and let a sweeper delete expired leases — conditionally, or the sweeper becomes the next race.

## How S3 Explorer fits

**Test connection** reports how many buckets the credentials can actually see before a profile is saved, which is the same reflex as probing a lock: verify the endpoint before you depend on it. The **per-request metrics dashboard** counts the API calls a session generated — `PUT`, `LIST`, `GET` and the rest, computed locally — and a lock loop losing every attempt is exactly the pattern it makes visible. The **Metadata** tab then shows the `write-id` and expiry you stored, so a stuck lease can be read without a CLI.

The `412` itself, and the `409` and `404` that share its branch, are covered error by error in [the S3 error-code guide](https://s3explorer.accessdevops.com/guides/s3-error-codes/?utm_source=blog&utm_medium=in_article&utm_campaign=conditional-writes-if-none-match), which walks the same statuses against AWS, R2, MinIO and Ceph.

## Checklist

- [ ] The endpoint answers `412 PreconditionFailed` to a second create-only `PUT` — verified this month, not at design time.
- [ ] It does not answer `501 NotImplemented`, and no code path silently drops the header on that error.
- [ ] The probe runs in CI against every endpoint the application writes to, replicas and DR included.
- [ ] Lock objects carry an owner and an expiry, and a sweeper exists for leases whose owner died.
- [ ] Every read-modify-write on a shared object uses `If-Match` with the ETag it read, never a plain `PUT`.
- [ ] Multipart uploads send the condition on `CompleteMultipartUpload`, not only on `CreateMultipartUpload`.
- [ ] `409 ConditionalRequestConflict`, `412 PreconditionFailed` and `404 NoSuchKey` reach three different code paths.
