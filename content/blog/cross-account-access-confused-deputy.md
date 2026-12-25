---
title: "Confused deputy in S3: trust a role ARN, not an account ID"
description: "An account ID in a role trust policy delegates to everyone in it. The keys that narrow it, which are absent on AssumeRole, and what two local servers answered."
date: 2026-12-25
author: "Clement Baranger"
tags: ["s3", "iam", "sts", "security"]
guide: provider-aws
related: [bucket-policy-allow-still-denied, assumerole-chaining-one-hour-ceiling]
---

A security review closed a finding on a role whose trust policy read `"Principal": {"AWS": "arn:aws:iam::111122223333:root"}`. One account, no asterisk, ticked. What the ARN does not say is who inside that account may use the role: an administrator there can attach `sts:AssumeRole` to a role it creates the next morning, and your trust policy never changes. The review saw a door with one key. The policy defined a door with the account's whole key ring.

## The short version

- A role's trust policy names who may assume it. Naming an account — `111122223333` or its `:root` ARN — delegates to everyone in that account, not to its root user.
- The account's administrator then picks which of its users and roles get `sts:AssumeRole`. Your policy neither sees nor blocks that choice.
- When a third-party service is the caller, another of its customers can be the actor it acts for; `sts:ExternalId` in the trust policy is the guard AWS documents for that case.
- `aws:SourceAccount` and `aws:SourceArn` guard a different relationship: a bucket policy that trusts an AWS service principal. A role assuming a role carries neither, so `StringEquals` on them in a trust policy matches nothing.
- Measured on 25 December 2026: one bucket policy returned 403 on SeaweedFS 4.50 and 200 on moto 5.2.7, and moto served the object even when the statement trusted the CloudTrail service principal.

## What actually happens

A role has two policies: the trust policy, saying who may call `sts:AssumeRole`, and the permissions policy, saying what the session may then do. The trust policy is a resource-based policy on the role, so a cross-account call needs an allow on both sides — in the trust policy, and in an identity-based policy in the caller's account ([troubleshooting access denied](https://docs.aws.amazon.com/IAM/latest/UserGuide/troubleshoot_access-denied.html)).

The account form delegates, in the documentation's own words: "This delegates authority to the account. When you allow access to a different account, an administrator in that account must then grant access to an identity (IAM user or role) in that account." And: "Using the account ARN in the Principal element does not limit permissions to only the root user of the account" ([Principal element](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_principal.html)).

On the day you write the account ID, every identity that account's administrator can create stands on the other side of the door, and the only thing between them and your bucket is a grant you will never read.

The confused deputy is the same delegation with a third party in the middle. In AWS's example, a monitoring company holds a role ARN for each customer; when a different customer supplies your ARN, the company assumes your role — its trust policy names the company's account — and uses the session for whoever supplied it ([confused deputy](https://docs.aws.amazon.com/IAM/latest/UserGuide/confused-deputy.html)). An external ID ties a call to your instance of the vendor's service: generated per customer by the vendor, written into the trust policy, sent by the caller in `AssumeRole` ([AssumeRole](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRole.html)).

Naming the role ARN narrows the door to one identity, with a catch: "If your `Principal` element in a role trust policy contains an ARN that points to a specific IAM role, then that ARN transforms to the role's unique principal ID when you save the policy." Delete and recreate the role and the stored ID matches nothing. The alternative, `aws:PrincipalArn` in a condition, compares names — it survives a recreation, and therefore accepts the new role.

Which keys exist depends on the caller ([global condition keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html)): `aws:PrincipalAccount` is present on all requests and returns `anonymous` for unsigned ones; `aws:PrincipalArn` holds the role ARN, not the session ARN; `aws:SourceAccount` is "included in the request context only when the call to your resource is being made directly by an AWS service principal", and `aws:SourceArn` likewise.

![Three statements compared: a trust policy that names an account, one that names a role with an external ID, and a bucket policy that trusts a service principal — plus which condition keys a cross-account AssumeRole actually carries](/diagrams/cross-account-access-confused-deputy.svg)

## Where it bites

| Trust policy says | What it trusts | How it fails |
|---|---|---|
| `Principal: {"AWS": "111122223333"}`, or its `:root` ARN | every identity that account's admin grants `sts:AssumeRole` to | no error; a role created tomorrow works without touching your policy |
| `Principal: {"AWS": "…:role/audit-reader"}` | that one role | delete and recreate it, and the trust breaks on the stored ID |
| `StringEquals aws:SourceAccount` | nothing: the key is absent for a role call | `AccessDenied` on every attempt |
| `StringEquals sts:ExternalId` | callers holding the ID | everyone else gets the same plain denial |
| `StringNotEquals aws:SourceAccount` | every caller that does not carry the key — all of them | the guard passes anyone |

Two sentences from the IAM reference do the damage in the last two rows. "If the key that you specify in a policy condition is not present in the request context, the values do not match and the condition is false." Its mirror: "If the policy condition requires that the key is not matched, such as `StringNotLike` or `ArnNotLike`, and the right key is not present, the condition is true" — with the advice to add a `Null: false` check when the point is that the key must exist ([condition operators](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_condition_operators.html)). A condition on a key the caller never carries fails closed inside an `Allow`, and fails open inside a negated `Allow`.

The error text hides which row you are on. A failed condition is an implicit denial, and what it produces is the same sentence a missing `Allow` produces: `User: arn:aws:iam::123456789012:user/John is not authorized to perform: sts:AssumeRole because no role trust policy allows the sts:AssumeRole action` ([access denied messages](https://docs.aws.amazon.com/IAM/latest/UserGuide/troubleshoot_access-denied.html)).

**What the guard is worth on a server that is not AWS.** I put the same bucket policy — `Principal: "*"`, `Action: s3:GetObject`, one condition — on a fresh bucket on two local implementations on 25 December 2026, with `scripts/deputy-condition-probe.py`:

```bash
python3 scripts/deputy-condition-probe.py http://127.0.0.1:18340 http://127.0.0.1:15000
```

| Statement on a fresh bucket | SeaweedFS 4.50 | moto 5.2.7 |
|---|---|---|
| no policy — anonymous GET | 403 | 403 |
| `Principal: "*"`, no condition | 200 | 200 |
| `Principal: "*"`, `StringEquals aws:SourceAccount` | 403 | 200 |
| `Principal: "*"`, `StringNotEquals aws:SourceAccount` | 200 | 200 |
| `Principal: "*"`, `StringEquals aws:PrincipalAccount: anonymous` | 403 | 200 |
| `Principal: {Service: cloudtrail.amazonaws.com}`, no condition | 403 | 200 |
| `Principal: {Service: cloudtrail.amazonaws.com}`, `StringEquals aws:SourceAccount` | 403 | 200 |

Both servers accepted every policy with a 200 from `PutBucketPolicy` and returned it intact from `GetBucketPolicy`. moto then served the object to an unsigned GET under all of them: it stores the `Condition` without evaluating it, and treats a service principal as everyone. A suite that uses moto to check "the bucket is not public" sees 200 where AWS answers 403; one that asserts the JSON contains the condition passes whatever the consequence. SeaweedFS, started with an identities file, refused every `StringEquals` on an absent key and allowed the `StringNotEquals` — the rule AWS documents, though it also denies the `aws:PrincipalAccount: anonymous` row AWS would match, so a server may simply treat an unknown key as any other absent key.

SeaweedFS's refusal of the anonymous GET under the CloudTrail statement came back verbatim:

```text
<?xml version="1.0" encoding="UTF-8"?>
<Error><Code>AccessDenied</Code><Message>Access Denied.</Message><Resource>/deputy-denied-x/report.txt</Resource><RequestId>18F47A914700219A28211E45</RequestId><Key>report.txt</Key><BucketName>deputy-denied-x</BucketName></Error>
```

No code beyond `AccessDenied`, no sign that a condition was evaluated. An AWS denial is just as silent, which is why the guard has to be tested from the other account rather than read back from the console.

## Doing it right

1. **Name the role, not the account.** For another AWS account the principal should be that account's role ARN; if a third party is the caller, add the external ID it gave you, which the vendor generates per customer and controls ([confused deputy](https://docs.aws.amazon.com/IAM/latest/UserGuide/confused-deputy.html)).

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "AllowAuditReaderOnly",
    "Effect": "Allow",
    "Principal": {"AWS": "arn:aws:iam::111122223333:role/audit-reader"},
    "Action": "sts:AssumeRole",
    "Condition": {"StringEquals": {"sts:ExternalId": "c7f3e9a1-6f2c-4d1c-9e0e-3b7d5a1c8e42"}}
  }]
}
```

2. **If the account has to stay, pin the name with a condition**: keep the account ARN as the principal and add `"ArnLike": {"aws:PrincipalArn": "arn:aws:iam::111122223333:role/audit-*"}`, or `aws:PrincipalAccount` for a hard account boundary that names no roles. Both keys are present on a signed `AssumeRole` — unlike the two `aws:Source*` keys.
3. **Call it once from the trusted account and once without the external ID.** A condition that did not match reads as "no role trust policy allows the sts:AssumeRole action", so the call that succeeds with `--external-id` and fails without it is the proof the guard is wired. `DurationSeconds` defaults to 3,600 and caps at 43,200 for the role, one hour under [role chaining](/blog/assumerole-chaining-one-hour-ceiling).
4. **Use the source keys where a service is the caller.** A bucket policy that admits `cloudtrail.amazonaws.com` needs `aws:SourceArn` for the trail and, when that ARN carries no account ID, `aws:SourceAccount` — as in the guide's two-statement CloudTrail example.
5. **Put a `Null` check beside every negated condition**, so a missing key cannot satisfy the statement by default. When two policies both allow and the request still fails, the order of evaluation rather than this document is the reason; [the five checks that must pass](/blog/bucket-policy-allow-still-denied) walk through them.
6. **Do not accept a stored policy as evidence.** `GetBucketPolicy` returning the condition proves the document, not that anything evaluates it. Assert a real request's status, and know which server's behaviour you are measuring — the matrix above is the difference.

## How S3 Explorer fits

Once the trust policy names the right role, the next question is what the resulting credentials can reach. S3 Explorer's AWS preset leaves the endpoint empty with virtual-hosted addressing, and **Test connection** validates the credentials and reports how many buckets they can see before the profile is saved. The per-request metrics tab then counts the LIST and GET calls the session generated — how you notice a trust policy that let the role list every bucket in the account. The [AWS connection settings](https://s3explorer.accessdevops.com/providers/aws/?utm_source=blog&utm_medium=in_article&utm_campaign=cross-account-access-confused-deputy) cover the profile fields, the region and temporary credentials.

## Checklist

- [ ] Trust policy names a role ARN, or the account with `aws:PrincipalArn` narrowed to role names.
- [ ] Third-party roles require `sts:ExternalId` in `StringEquals`, and the value came from the vendor.
- [ ] Service-principal statements carry `aws:SourceArn`, plus `aws:SourceAccount` when that ARN has no account ID.
- [ ] Every negated condition sits beside a `Null: false` existence check.
- [ ] An `AssumeRole` from the trusted role succeeds, and the same call without the external ID is refused with `AccessDenied`.
- [ ] An attempt from an untrusted account or role returns "no role trust policy allows the sts:AssumeRole action".
- [ ] Role deletions and recreations are recorded: a role-ARN principal does not survive one.
- [ ] No test relies on a stored condition as proof of enforcement.
