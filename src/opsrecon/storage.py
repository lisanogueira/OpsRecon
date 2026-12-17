"""Layout do bucket e acesso ao S3."""

from __future__ import annotations

import functools
import json
import os
import re
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config

from opsrecon.schema import is_iso_date

INCOMING_KEY = re.compile(r"incoming/(\d{4}-\d{2}-\d{2})/([A-Za-z0-9_.\-]+)")


@functools.cache
def client(service: str) -> Any:
    region = os.environ.get("AWS_REGION", "us-east-1")
    options: dict[str, Any] = {"retries": {"mode": "standard", "max_attempts": 3}}
    if service == "s3":
        # SigV4 e endpoint regional: exigidos pelos links temporários.
        options.update(signature_version="s3v4", s3={"addressing_style": "virtual"})
    return boto3.client(service, region_name=region, config=Config(**options))


@dataclass(frozen=True)
class IncomingFile:
    bucket: str
    key: str
    etag: str
    size: int
    version_id: str | None = None

    @classmethod
    def from_event(cls, detail: dict) -> IncomingFile:
        """Lê o ``detail`` do evento "Object Created" do EventBridge."""
        obj = detail["object"]
        return cls(
            bucket=detail["bucket"]["name"],
            key=obj["key"],
            etag=obj.get("etag", ""),
            size=int(obj.get("size", 0)),
            version_id=obj.get("version-id"),
        )

    @property
    def name(self) -> str:
        return self.key.rsplit("/", 1)[-1]

    @property
    def extension(self) -> str:
        return self.name.rsplit(".", 1)[-1].lower() if "." in self.name else ""

    @property
    def business_date(self) -> str | None:
        match = INCOMING_KEY.fullmatch(self.key)
        return match[1] if match and is_iso_date(match[1]) else None

    @property
    def quarantine_key(self) -> str:
        safe_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", self.name)[-150:]
        folder = self.business_date or "unknown-date"
        return f"quarantine/{folder}/{self.etag[:8] or 'no-etag'}-{safe_name}"

    @property
    def location(self) -> dict[str, str]:
        location = {"Bucket": self.bucket, "Key": self.key}
        if self.version_id:
            # Fixa a versão: um reenvio durante a execução não troca os dados.
            location["VersionId"] = self.version_id
        return location

    def read(self) -> bytes:
        return client("s3").get_object(**self.location)["Body"].read()


def result_key(business_date: str, file_name: str) -> str:
    return f"processed/date={business_date}/file={file_name}/result.parquet"


def report_key(business_date: str, file_name: str, artifact: str) -> str:
    return f"reports/date={business_date}/file={file_name}/{artifact}"


def put(bucket: str, key: str, body: bytes, content_type: str) -> None:
    client("s3").put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type)


def put_json(bucket: str, key: str, document: Any) -> None:
    body = json.dumps(document, ensure_ascii=False, indent=2).encode()
    put(bucket, key, body, "application/json; charset=utf-8")


def get_json(bucket: str, key: str) -> Any:
    return json.loads(client("s3").get_object(Bucket=bucket, Key=key)["Body"].read())
