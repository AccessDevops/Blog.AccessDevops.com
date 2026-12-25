#!/usr/bin/env python3
"""Que vaut une condition aws:SourceAccount sur un serveur S3 compatible ?

Le garde-fou « confused deputy » d'AWS s'écrit dans une politique de ressource :
un Allow au principal concerné, plus une Condition. La question mesurée ici est
ce que devient ce même document servi par deux implémentations locales — la clé
est-elle évaluée, ignorée, ou le document est-il refusé ?

Chaque ligne travaille sur un bucket neuf : aucun état d'une ligne précédente ne
peut expliquer la suivante (une ACL posée par un test antérieur suffit à changer
la réponse d'un GET anonyme).

    docker run -d --name deputy-weed -p 127.0.0.1:18340:8333 \
        -v $PWD/s3.json:/etc/seaweedfs/s3.json:ro chrislusf/seaweedfs:latest \
        server -dir=/data -s3 -s3.port=8333 -s3.config=/etc/seaweedfs/s3.json
    moto_server -p 15000 &
    ~/.hermes/cache/scratch/venv/bin/python scripts/deputy-condition-probe.py \
        http://127.0.0.1:18340 http://127.0.0.1:15000

Aucun secret réel : la clé de sonde est neutre et l'identité vit dans s3.json,
créée par le serveur.
"""
from __future__ import annotations

import json
import sys

import boto3
import requests
from botocore.exceptions import ClientError

KEY = "probeaccesskey"
SECRET = "probesecretkeyvalue1234567890"
OBJECT = "report.txt"

CASES: list[tuple[str, object, dict | None]] = [
    ("no bucket policy", None, None),
    ("Principal *, no Condition", "*", None),
    ("Principal *, StringEquals aws:SourceAccount 111122223333",
     "*", {"StringEquals": {"aws:SourceAccount": "111122223333"}}),
    ("Principal *, StringNotEquals aws:SourceAccount 111122223333",
     "*", {"StringNotEquals": {"aws:SourceAccount": "111122223333"}}),
    ("Principal *, StringEquals aws:PrincipalAccount anonymous",
     "*", {"StringEquals": {"aws:PrincipalAccount": "anonymous"}}),
    ("Principal Service cloudtrail.amazonaws.com, no Condition",
     {"Service": "cloudtrail.amazonaws.com"}, None),
    ("Principal Service cloudtrail, StringEquals aws:SourceAccount",
     {"Service": "cloudtrail.amazonaws.com"},
     {"StringEquals": {"aws:SourceAccount": "111122223333"}}),
]


def client(endpoint: str):
    return boto3.client(
        "s3", endpoint_url=endpoint, aws_access_key_id=KEY,
        aws_secret_access_key=SECRET, region_name="us-east-1",
    )


def policy(bucket: str, principal: object, conditions: dict | None) -> str:
    stmt: dict = {
        "Sid": "Probe", "Effect": "Allow", "Principal": principal,
        "Action": ["s3:GetObject"], "Resource": f"arn:aws:s3:::{bucket}/*",
    }
    if conditions is not None:
        stmt["Condition"] = conditions
    return json.dumps({"Version": "2012-10-17", "Statement": [stmt]})


def anon(endpoint: str, bucket: str) -> str:
    r = requests.get(f"{endpoint}/{bucket}/{OBJECT}", timeout=15)
    return f"{r.status_code} {r.reason}"


def run(endpoint: str) -> None:
    s3 = client(endpoint)
    print(f"\n=== {endpoint} ===")
    print(f"  {'case':<64} put  anonymous GET")
    for i, (label, principal, conditions) in enumerate(CASES, start=1):
        bucket = f"deputy-probe-{i}"
        s3.create_bucket(Bucket=bucket)
        s3.put_object(Bucket=bucket, Key=OBJECT, Body=b"quarterly")
        put = "—"
        if principal is not None:
            try:
                s3.put_bucket_policy(Bucket=bucket,
                                     Policy=policy(bucket, principal, conditions))
                put = "200"
            except ClientError as exc:
                e = exc.response.get("Error", {})
                put = f"{e.get('Code')}"
        print(f"  {label:<64} {put:<4} {anon(endpoint, bucket)}")


if __name__ == "__main__":
    for url in sys.argv[1:] or ["http://127.0.0.1:18340"]:
        run(url)
