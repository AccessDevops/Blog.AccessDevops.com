---
title: "Deleting a million versions without the console"
description: "A versioned bucket bills every save. Only a delete naming the version frees it. Measured: 3,000 versions in 3 DeleteObjects calls, 326 ms vs 26.5 s."
date: 2026-12-23
author: "Clement Baranger"
tags: ["s3", "versioning", "operations"]
guide: incomplete-multipart-uploads
related: [delete-markers-204-does-nothing, versioning-storage-cost-model]
---

A bucket holding 1,000,000 keys, versioned since the first day, does not contain 1,000,000 objects. It contains every save of each of them. At 5 MiB a version that is 1,000,000 × 5 MiB = 4,882.81 GiB, billed at $0.023 per GB-month in us-east-1 from the offer file of 10 December 2026: $112.30 a month. The console removes a version one object's history at a time, and the request that looks like the fix — a `DELETE`, or a `ListObjectsV2` loop feeding `DeleteObjects` — frees nothing, because the listing it is built from carries no version IDs.

## The short version

- With versioning on, every overwrite adds a version and S3 bills each version as a whole object: 1,000,000 × 5 MiB is 4,882.81 GiB, **$112.30 a month** at the us-east-1 rate of 10 December 2026.
- Only a delete that names the version removes it. A plain `DELETE` writes a delete marker above it and frees no bytes.
- `DeleteObjects` takes at most 1,000 keys per call. Their version IDs come from `ListObjectVersions`, which returns at most 1,000 entries per page.
- Removing 3,000 versions took **3 requests, 326 to 481 ms** on moto 5.2.7 and **3 requests, 25.4 to 26.5 s** on SeaweedFS 4.50: batching cuts requests, not per-key work.
- The requests cost $0.005 to list and $0.005, or nothing, to delete. The storage line is the one worth $112.30.

## What actually happens

Versioning turns every `PUT` into a new version and keeps the old one. The [documentation on deleting object versions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeletingObjectVersions.html) says it twice: "When versioning is enabled, a simple `DELETE` cannot permanently delete an object", and "Normal Amazon S3 rates apply for every version of an object that is stored and transferred, including noncurrent object versions." Nothing on the invoice separates versions you meant to keep from versions a nightly job overwrote.

Bulk deletion is one request, `DeleteObjects`: `POST /?delete` with an XML body listing `Key` and `VersionId`. The [API reference](https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObjects.html) gives the ceiling — "a list of up to 1,000 keys" — and requires `s3:DeleteObjectVersion` to remove a specific version. The manifest comes from `ListObjectVersions`, which needs `s3:ListBucketVersions` (the reference flags the name difference) and pages at 1,000 entries.

![Diagram: three versions of one key are listed by ListObjectVersions in pages of 1,000 Key and VersionId entries, then removed by DeleteObjects at 1,000 keys per request — 3 requests for 3,000 versions, measured at 326 to 481 ms on moto and about 26 s on SeaweedFS](/diagrams/batch-delete-versions-at-scale.svg)

The probe writes 1,000 keys × 3 versions, walks them, and deletes every version in batches of 1,000, counting HTTP requests with a botocore `before-send` hook:

```bash
python3 scripts/batch-delete-versions.py --endpoint http://127.0.0.1:15000 --label moto
python3 scripts/batch-delete-versions.py --endpoint http://127.0.0.1:18333 --label seaweedfs
```

```text
moto 5.2.7
  listing: 3 page(s), 3000 versions, 0 delete markers, 3 HTTP request(s), 2561 ms
  delete: 3 DeleteObjects call(s) for 3000 versions, 326 ms, 9,192 versions/s
  remaining after delete: 0 versions, 0 delete markers
  one DELETE per version: 300 versions in 3007 ms, 100 versions/s, 300 HTTP request(s)
  page limit: 600 current versions + 600 delete markers (1200 entries) listed in 2 page(s)

seaweedfs 4.50
  listing: 3 page(s), 3000 versions, 0 delete markers, 3 HTTP request(s), 1454 ms
  delete: 3 DeleteObjects call(s) for 3000 versions, 26468 ms, 113 versions/s
  remaining after delete: 0 versions, 0 delete markers
  one DELETE per version: 300 versions in 2303 ms, 130 versions/s, 300 HTTP request(s)
  page limit: 600 current versions + 600 delete markers (1200 entries) listed in 2 page(s)
```

Same three requests on both servers; the 80-fold gap in wall time is the server's per-key work. Deleted one request at a time, 300 versions took 2.3 to 3.0 s on either server — batching changed 300 requests to 1 and the wall clock only where the server is fast. A second run of the same probe reported 481 ms (6,241/s) on moto and 25,393 ms (118/s) on SeaweedFS: the times move with the host, the ratio repeats. Pricing the million-version job from the same offer file:

```bash
python3 scripts/batch-delete-cost.py --versions 1000000 --size-mib 5 --rate 113 \
  --rate-label "SeaweedFS 4.50" --rate2 9192 --rate2-label "moto 5.2.7"
```

| line | quantity | USD |
| --- | --- | --- |
| storage, $0.023/GB-month | 1,000,000 versions × 5 MiB = 4,882.81 GiB | $112.30 / month |
| `ListObjectVersions` | 1,000 pages | $0.005 |
| `DeleteObjects` | 1,000 calls | $0.005 |
| wall clock at 9,192/s (moto) | 1,000,000 versions | 109 s |
| wall clock at 113/s (SeaweedFS) | 1,000,000 versions | 2.46 h |

The [pricing page](https://aws.amazon.com/s3/pricing/) says "DELETE and CANCEL requests are free"; a `DeleteObjects` call is an HTTP POST, which the offer file prices in `Requests-Tier1` as "PUT, COPY, POST, or LIST". Either way the requests are fractions of a cent.

## Where it bites

| what the script does | what came back, 23 December 2026 |
| --- | --- |
| `DeleteObjects` on a versioned key, no `VersionId` | `200`, `Deleted` entry carries `DeleteMarker: true`; 2 versions became 2 versions + 1 marker |
| 1,001 keys in one `DeleteObjects` call | moto: `200`, 1,001 deleted. SeaweedFS: `400 MalformedXML` |
| `VersionId` that does not exist | both: `200`, listed under `Deleted` |
| `Content-MD5` header removed | both: `200` |

**The error, unedited.** Asked for 1,001 keys, SeaweedFS 4.50 answers:

```text
400 MalformedXML: The XML you provided was not well-formed or did not validate against our published schema.
```

moto 5.2.7 accepts the body and reports 1,001 deletions. AWS documents the 1,000-key ceiling and does not promise this code, so the ceiling has to be enforced in the client.

**`Deleted` is not proof.** Both servers list a nonexistent `VersionId` under `Deleted`, and the reference describes the same forgiving answer for a missing key: "Amazon S3 confirms the deletion by returning the result as deleted." Verify with a second listing.

**The listing with no versions in it.** A `ListObjectsV2` loop gives keys only, so the batch carries no `VersionId` and adds markers instead of freeing bytes — [the 204 that deletes nothing](/blog/delete-markers-204-does-nothing) at a million-key scale. The bill does not move, and `ListObjectsV2` reports a small bucket because it returns one entry per key name.

**Delete markers spend page space.** 600 versions plus 600 markers took 2 pages on both servers: 1,200 entries against a 1,000-entry limit, and "each object version counts fully as an object" per the [userguide](https://docs.aws.amazon.com/AmazonS3/latest/userguide/list-obj-version-enabled-bucket.html). A manifest sized as `versions / 1000` pages is too short, and truncation is silent unless `IsTruncated` is followed to the end.

**A header AWS requires and local servers ignore.** `Content-MD5` is documented as required for all Multi-Object Delete requests on general purpose buckets. Stripped, both local servers answered `200` — a hand-rolled client passes every test at home and fails on AWS.

**MFA Delete fails the whole request,** "even if there are non-versioned objects you are trying to delete". The batch does not half-succeed.

**Rate is not the bottleneck a per-key script fears.** AWS documents at least 3,500 PUT/COPY/POST/DELETE requests per second per partitioned prefix, answered `503 Slow Down`. Batched, a million versions are 1,000 requests; one at a time they are 1,000,000 — a 286-second floor at that ceiling before retries. The storage arithmetic on one object saved fifty times is walked in [what versioning really costs](/blog/versioning-storage-cost-model).

## Doing it right

**1. Let lifecycle do the recurring part.** For versions that expire by age, a rule needs no client:

```json
{
  "Rules": [{
    "ID": "expire-noncurrent-versions",
    "Status": "Enabled",
    "Filter": {"Prefix": "logs/"},
    "NoncurrentVersionExpiration": {"NoncurrentDays": 30, "NewerNoncurrentVersions": 3}
  }]
}
```

The [lifecycle elements reference](https://docs.aws.amazon.com/AmazonS3/latest/userguide/intro-lifecycle-rules.html) calls `NoncurrentVersionExpiration` the action that "permanently delete noncurrent versions", aged by `NoncurrentDays`, with `NewerNoncurrentVersions` retaining 1 to 100 of the newest; a bucket holds 1,000 rules, not adjustable. `Expiration` on a versioned bucket adds a delete marker instead — only `NoncurrentVersionExpiration` removes versions.

**2. Build the manifest from the version listing.**

```python
import boto3

s3 = boto3.client("s3")
batch, marker = [], {}
while True:
    r = s3.list_object_versions(Bucket="logs", MaxKeys=1000, **marker)
    batch += [{"Key": v["Key"], "VersionId": v["VersionId"]}
              for v in r.get("Versions", []) if not v["IsLatest"]]
    if len(batch) >= 1000:
        s3.delete_objects(Bucket="logs", Delete={"Objects": batch[:1000], "Quiet": True})
        batch = batch[1000:]
    if not r.get("IsTruncated"):
        break
    marker = {"KeyMarker": r["NextKeyMarker"], "VersionIdMarker": r["NextVersionIdMarker"]}
```

`IsLatest` keeps the current version of each key alive; without that filter the previous version becomes current again. Enforce 1,000 entries in the client and read `Errors` in every response.

**3. Verify with a listing, not with `Deleted`.** Walk the prefix again with `ListObjectVersions`; the response's `Deleted` entries include keys that were never there.

**4. If you sign by hand, add `Content-MD5`.** SDKs do; a raw SigV4 client has to. Test ten keys against AWS before pointing a job at a million.

**5. Measure the wall clock on 3,000 versions first.** On a server that does the per-key work slowly, a million versions is hours however the requests are packed.

## How S3 Explorer fits

The Versions tab on an object lists every version the listing above would return, so the keys carrying a year of history can be found before a script is written against them. The per-request metrics dashboard counts the API calls a session generated — LIST, GET and DELETE included — computed locally in the app, and multiple connection profiles let the same bucket be checked from two endpoints without rewriting a config. The other invisible storage line is covered in [finding and deleting abandoned multipart uploads](https://s3explorer.accessdevops.com/guides/incomplete-multipart-uploads/?utm_source=blog&utm_medium=in_article&utm_campaign=batch-delete-versions-at-scale).

## Checklist

- [ ] The version count came from a complete `ListObjectVersions` walk, not from `ListObjectsV2`.
- [ ] The manifest carries `Key` and `VersionId` pairs, and only versions worth removing (`IsLatest` false or a date cut-off).
- [ ] Every `DeleteObjects` body has 1,000 entries or fewer, enforced in the client.
- [ ] Each response's `Errors` list is read and retried.
- [ ] Success is confirmed by a second listing.
- [ ] A `Content-MD5` header is on every `DeleteObjects` request.
- [ ] A `NoncurrentVersionExpiration` rule covers the versions that expire by age.
- [ ] The wall clock was measured on a sample first.

## Sources

- [Deleting object versions from a versioning-enabled bucket](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeletingObjectVersions.html): a simple `DELETE` cannot permanently delete on a versioned bucket; normal rates apply to noncurrent versions; `NoncurrentVersionExpiration` permanently removes them.
- [DeleteObjects API reference](https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObjects.html): up to 1,000 keys, `s3:DeleteObjectVersion`, `Content-MD5` required, quiet mode, missing objects reported as deleted, MFA Delete failing the request, a `MalformedXML` sample.
- [Listing objects in a versioning-enabled bucket](https://docs.aws.amazon.com/AmazonS3/latest/userguide/list-obj-version-enabled-bucket.html): each object version counts fully as an object, 1,000 per request, paginated by `NextKeyMarker` / `NextVersionIdMarker`.
- [Lifecycle configuration elements](https://docs.aws.amazon.com/AmazonS3/latest/userguide/intro-lifecycle-rules.html): `NoncurrentDays`, `NewerNoncurrentVersions` (1–100), 1,000 rules per bucket.
- [Amazon S3 pricing](https://aws.amazon.com/s3/pricing/): "DELETE and CANCEL requests are free".
- AWS S3 offer file, us-east-1, publication 2026-12-10, version `20261210175531`: `Requests-Tier1` $0.005 per 1,000 ("PUT, COPY, POST, or LIST requests"), storage "$0.023 per GB - first 50 TB / month of storage used".
- Measured 23 December 2026 against moto 5.2.7 and SeaweedFS 4.50 with boto3 1.45.7: `scripts/batch-delete-versions.py`, priced by `scripts/batch-delete-cost.py`.
