---
title: "S3 delete markers: the 204 that deletes nothing"
description: "A DELETE on a versioned bucket answers 204 and removes no bytes. What the marker is, how to prove it exists, and which half of it you actually pay for."
date: 2026-12-07
author: "Clement Baranger"
tags: ["s3", "versioning", "troubleshooting"]
guide: s3-error-codes
related: [incomplete-multipart-storage-leak, bucket-policy-allow-still-denied]
---

A nightly cleanup job deletes 400 GB from a bucket with versioning switched on. Every key answers `204 No Content`, the log says "deleted", and the storage line on next month's bill does not move. Nothing is broken: the request did what S3 defines it to do, which is to write a small placeholder and leave the data where it was. One million times over, that looks like this — a million `DELETE`s cost $0.40 in requests, the markers they leave cost $0.0013 a month, and the 4,882 GiB they hide cost $112.30 a month.

## The short version

- A `DELETE` without a `versionId` on a versioned bucket removes no bytes. It writes a delete marker, which becomes the current version, and every later `GET` without a `versionId` answers `404` as though the object were gone.
- The API answers `204 No Content` whether it deleted data or wrote a marker, so the status code cannot tell you which happened. The `x-amz-delete-marker: true` header and `ListObjectVersions` can.
- From the us-east-1 price list of 25 November 2026: one million simple `DELETE`s cost $0.40, and the markers they leave cost $0.0013 a month, because a marker is billed as the size of its key name and nothing else.
- The noncurrent versions those markers hide are billed as whole objects — $112.30 a month for a million 5 MiB versions at $0.023 per GB-month. The money is in the data, never in the marker.
- Deleting the same key again does not undo the first delete: it stacks a second marker on top. Removing the marker by its version ID is what brings the object back.

## What actually happens

A delete marker has a key name and a version ID like any other object, and it becomes the current version of that key the moment it is written. It carries no data and no ACL. The [S3 documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeleteMarker.html) is blunt about the intent: "Because the object is in a versioning-enabled bucket, the object is not deleted. But the delete marker makes Amazon S3 behave as if the object is deleted." Everything else follows from "behave as if".

Two requests therefore get two answers. A `GET` **without** a version ID, when the current version is a marker, returns `404 Not Found` plus a response header `x-amz-delete-marker: true`. A `GET` **with** the marker's own version ID returns `405 Method Not Allowed`, the same header, and a `Last-Modified` timestamp — 405 because no method can return data from an object that has none. The header never returns `false`; its absence is what means "real version".

Underneath, the previous version is untouched and noncurrent. S3 bills every version as a whole object, not a diff, so the bytes of a deleted file keep costing what they cost before the delete — the same invisibility that makes [unfinished multipart uploads](/blog/incomplete-multipart-storage-leak) expensive. The marker itself is almost free, because the documentation gives its storage as "equal to the size of the key name", one to four bytes per character in UTF-8, in S3 Standard.

![Diagram of one versioned key: the object before deletion, the DELETE without a versionId, and the state after, with the delete marker current on top of the noncurrent 5 MiB version that is still billed](/diagrams/delete-markers-204-does-nothing.svg)

Pricing that from the published offer file rather than from memory:

```bash
python3 scripts/delete-marker-cost.py --deletes 1000000 --key-length 61 --object-size 5MiB
```

| line | quantity | USD/month |
| --- | --- | --- |
| delete markers, storage (key names) | 0.0568 GiB | $0.0013 |
| the versions they hide, storage | 4,882.81 GiB | $112.30 |
| the `DELETE` requests themselves | 1,000,000 | $0.40 |
| the same count as `LIST` requests | 1,000,000 | $5.00 |

Price list publication 2026-11-25, offer version `20261125152611`: Standard $0.023 per GB-month, `Requests-Tier2` (GET and all other requests, `DELETE` included) $0.004 per 10,000, `Requests-Tier1` (PUT, COPY, POST, LIST) $5.00 per million. The last two rows are the ones people misread: deleting a million objects is cheap, and asking for the listing that would reveal them costs twelve times more.

Then the quiet part. Nothing tells a cleanup script that it failed. `DeleteObject` answers `204` in a plain bucket, where it removed the bytes, and `204` in a versioned one, where it did not. The only differences are two response headers.

```text
DELETE /reports/q4.pdf HTTP/1.1
Host: bucket.s3.eu-west-1.amazonaws.com

HTTP/1.1 204 No Content
x-amz-delete-marker: true
x-amz-version-id: 3HL4kqtJlcpXroDTDmJ+rmSpXd3dIbrHY+MTRCxf3vjVBH40Nr8X8gdRQBpUMLUo
```

The `x-amz-version-id` on a simple delete is not the deleted version. It is the ID of the marker just created: the response hands back an identifier for the thing now standing in front of your data.

## Where it bites

**The retry that multiplies.** A simple `DELETE` where the current version is already a marker removes nothing and inserts another marker with a unique ID — [Managing delete markers](https://docs.aws.amazon.com/AmazonS3/latest/userguide/ManagingDelMarkers.html) says so in as many words: "Amazon S3 does not delete the delete marker, but instead `PUTs` another delete marker." A job that retries three times on a timeout writes three entries for the same key.

**The key that never existed.** A bug report against the AWS SDK for Go found markers created for keys that had never been uploaded; AWS answered that this "is the expected and documented behavior". A cleanup loop walking an externally-supplied list of 100,000 keys therefore creates 100,000 markers for objects that do not exist. Where a retention rule applies, those markers cannot be removed and the bucket cannot be emptied until they expire.

**The header that decides recoverability.** This is where implementations part company, measurably. The same sequence against two local servers, moto 5.2.7 and SeaweedFS 4.50:

```bash
python3 scripts/delete-marker-probe.py --endpoint http://127.0.0.1:15000 --bucket dmprobe
python3 scripts/delete-marker-probe.py --endpoint http://127.0.0.1:18340 --bucket dmprobe
```

| step | moto 5.2.7 | SeaweedFS 4.50 | what AWS documents |
| --- | --- | --- | --- |
| `DELETE` without a versionId | `204` + `x-amz-delete-marker: true` | `204` + `x-amz-delete-marker: true` | `204`, marker created |
| `HEAD` after the delete | `404` + `x-amz-delete-marker: true` + version ID | `404`, neither header | `404` + `x-amz-delete-marker: true` |
| `GET` on the marker's versionId | `404 NoSuchVersion` | `404 NoSuchKey` | `405 MethodNotAllowed` + header + `Last-Modified` |
| `DELETE` on a key never written | `204`, no marker created | `204`, marker created | `204`, marker created |

The `HEAD` row is the dangerous one. A client that separates "deleted, restorable" from "never existed" by reading `x-amz-delete-marker` works against moto and against AWS, and silently reports "never existed" against SeaweedFS, which returns a bare `404` carrying only `x-amz-request-id`. The error text differs too, and both differ from AWS:

```text
An error occurred (NoSuchVersion) when calling the GetObject operation: The specified version does not exist.
An error occurred (NoSuchKey) when calling the GetObject operation: The specified key does not exist.
```

**The permanent delete that looks identical.** Pass a `versionId` and the same call removes bytes for good: no marker, no recovery. The response still says `204`, and still carries `x-amz-delete-marker: true` when the version removed *was* a marker. Two outcomes, one status code.

**The listing that lies by omission.** `ListObjectsV2` never returns markers. Only `ListObjectVersions` does, and it needs `s3:ListBucketVersions` — a different permission from `s3:ListBucket`, which is what most read-only roles get. A script holding only `s3:ListBucket` sees an empty prefix and reports an empty prefix, and the authorisation order behind that `403` is the one described in [when two policies allow and the request still fails](/blog/bucket-policy-allow-still-denied). It is also why the console shows nothing until somebody enables the versions toggle.

## Doing it right

**1. Read the versioning state first.** `GetBucketVersioning` answers `Enabled`, `Suspended`, or nothing at all — no `Status` means unversioned, where the delete was real.

```bash
aws s3api get-bucket-versioning --bucket acme-reports
```

**2. List versions, not objects.** This is the only call that shows markers, with `IsLatest` telling you which one stands in front of the data:

```bash
aws s3api list-object-versions --bucket acme-reports --prefix reports/q4.pdf \
  --query 'DeleteMarkers[].{version: VersionId, latest: IsLatest, when: LastModified}'
```

**3. Undo a delete by removing the marker.** Needs the marker's own version ID and `s3:DeleteObjectVersion`:

```bash
aws s3api delete-object --bucket acme-reports --key reports/q4.pdf \
  --version-id 3HL4kqtJlcpXroDTDmJ+rmSpXd3dIbrHY+MTRCxf3vjVBH40Nr8X8gdRQBpUMLUo
```

**4. Bound the invisible storage with two lifecycle actions.** `NoncurrentVersionExpiration` removes old data versions; `ExpiredObjectDeleteMarker` removes a lone marker once every version behind it is gone. They are separate, and one does not imply the other:

```bash
aws s3api put-bucket-lifecycle-configuration --bucket acme-reports \
  --lifecycle-configuration file://lifecycle.json
```

```json
{
  "Rules": [{
    "ID": "bound-noncurrent-and-markers",
    "Status": "Enabled",
    "Filter": { "Prefix": "reports/" },
    "NoncurrentVersionExpiration": { "NoncurrentDays": 30 },
    "Expiration": { "ExpiredObjectDeleteMarker": true }
  }]
}
```

**5. Make the job assert, not assume.** Read `DeleteMarker` from the response instead of the status code:

```python
r = s3.delete_object(Bucket=bucket, Key=key)
if r.get("DeleteMarker"):
    log.warning("%s still occupies storage; marker %s is current", key, r["VersionId"])
```

**6. Run the probe once against your own endpoint.** Four steps, two minutes, and you know whether your provider reports the marker on `HEAD` — the difference between a restore tool that works and one that says the file never existed.

## How S3 Explorer fits

A delete marker is invisible in every flat listing, which is why the case goes unnoticed for months: S3 Explorer's **Versions** tab shows each object's versions with the delete marker in the list, so the 5 MiB that "disappeared" sits one row under the marker that hid it, and folder navigation with sizes answers the same question at prefix level. **Test connection** reports how many buckets the credentials actually reach, which is the quickest way to see that a profile is scoped to a single prefix. The status codes involved — `404` with a marker header, `405` for the marker's own version, `403` when `s3:ListBucketVersions` is missing — are collected in [the S3 error-code guide](https://s3explorer.accessdevops.com/guides/s3-error-codes/?utm_source=blog&utm_medium=in_article&utm_campaign=delete-markers-204-does-nothing).

## Checklist

- [ ] `GetBucketVersioning` has been called on the bucket and the answer is written down, not assumed.
- [ ] The cleanup job reads `DeleteMarker` from the response, not the `204`.
- [ ] Keys a job deletes are known to exist, or the markers are bounded by lifecycle.
- [ ] `ListObjectVersions` works under the role the tooling runs as, `s3:ListBucketVersions` included.
- [ ] A restore drill has removed a marker by version ID and confirmed the object returned with a `200`.
- [ ] `NoncurrentVersionExpiration` and `ExpiredObjectDeleteMarker` are both set where storage must shrink.
- [ ] The endpoint in use was probed for `x-amz-delete-marker` on `HEAD`, and the answer recorded.
- [ ] Everyone allowed to send a `versionId` knows that call removes bytes permanently.

## Sources

- [Working with delete markers](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeleteMarker.html), read 7 December 2026: a marker has no data and no ACL; `GET` without a version ID answers `404` with `x-amz-delete-marker: true`; `GET` with a marker's version ID answers `405` with the header and `Last-Modified`; marker storage "is equal to the size of the key name", in S3 Standard; markers are visible only through `ListObjectVersions`.
- [Managing delete markers](https://docs.aws.amazon.com/AmazonS3/latest/userguide/ManagingDelMarkers.html): a simple `DELETE` on a marker "does not delete the delete marker, but instead `PUTs` another delete marker"; removing a marker makes the previous version current; `ExpiredObjectDeleteMarker` applies when all versions are gone and one marker remains.
- [DeleteObject API reference](https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObject.html): `204` on success; `x-amz-version-id` "returns the version ID of the delete marker created as a result of the DELETE operation"; the suspended-versioning case; `s3:DeleteObjectVersion` required to remove a specific version.
- [How S3 Versioning works](https://docs.aws.amazon.com/AmazonS3/latest/userguide/versioning-workflows.html): "Normal Amazon S3 rates apply for every version of an object that is stored"; three versions are billed as three objects.
- [ListObjectVersions API reference](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectVersions.html): requires `s3:ListBucketVersions`.
- [aws-sdk-go-v2 issue 2607](https://github.com/aws/aws-sdk-go-v2/issues/2607), April 2024: markers created for keys that do not exist, answered as "the expected and documented behavior".
- Amazon S3 offer file, us-east-1, publication 2026-11-25, offer version `20261125152611`: `TimedStorage-ByteHrs` $0.023/GB-month, `Requests-Tier1` $0.005/1,000, `Requests-Tier2` $0.0004/1,000.
- Measured 7 December 2026 with `scripts/delete-marker-probe.py` against moto 5.2.7 and SeaweedFS 4.50, priced with `scripts/delete-marker-cost.py`; the diagram comes from `scripts/delete-marker-diagram.py`.
